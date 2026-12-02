"""R2-F11 isolated blind-test MVP.

Only SIMULATION records are enabled in this phase. No official draw fetch, real
target prediction, formal record, scheduler, or production mode is implemented.
The scorer is imported read-only from the hash-verified frozen P2 archive.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

EXPECTED_P2_SHA256 = "8e32c1bb2d9819caebf09fa07822c9820fd1f565c472a5e05f030d25f6044808"
ALGORITHM_VERSION = "R2-F11 V2.0-P2"
FORMAL_MODE_ENABLED = False


class BlindtestError(RuntimeError):
    code = "BLINDTEST_ERROR"


class DuplicatePrediction(BlindtestError):
    code = "DUPLICATE_PREDICTION"


class DuplicateVerification(BlindtestError):
    code = "DUPLICATE_VERIFICATION"


class DataValidationError(BlindtestError):
    code = "DRAW_DATA_INVALID"


class SourceConflictError(BlindtestError):
    code = "SOURCE_CONFLICT"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def verify_p2_archive(p2_zip: Path) -> str:
    raw = p2_zip.read_bytes()
    actual = sha256_bytes(raw)
    if actual != EXPECTED_P2_SHA256:
        raise BlindtestError(f"P2_HASH_MISMATCH:{actual}")
    with zipfile.ZipFile(p2_zip) as zf:
        if zf.testzip() is not None:
            raise BlindtestError("P2_ZIP_CORRUPT")
        required = "R2-F11-REBUILT-V2.0/src/r2_f11/core.py"
        if required not in zf.namelist():
            raise BlindtestError("P2_CORE_MISSING")
    return actual


def load_frozen_scorer(p2_zip: Path, work_dir: Path):
    """Extract only the immutable core module into a disposable temp directory."""
    with zipfile.ZipFile(p2_zip) as zf:
        member = "R2-F11-REBUILT-V2.0/src/r2_f11/core.py"
        source = zf.read(member)
    module_path = work_dir / "frozen_p2_core.py"
    module_path.write_bytes(source)
    spec = importlib.util.spec_from_file_location("r2_f11_frozen_p2_core", module_path)
    if spec is None or spec.loader is None:
        raise BlindtestError("P2_IMPORT_SPEC_FAILED")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.score_next


def validate_draw(draw, expected_issue: str, source_issue: str):
    if source_issue != expected_issue:
        raise DataValidationError("DRAW_ISSUE_MISMATCH")
    if not isinstance(draw, (list, tuple)) or len(draw) != 20:
        raise DataValidationError("DRAW_MUST_CONTAIN_20_NUMBERS")
    if any(type(n) is not int or n < 1 or n > 80 for n in draw):
        raise DataValidationError("DRAW_NUMBER_OUT_OF_RANGE_OR_NOT_INTEGER")
    if len(set(draw)) != 20:
        raise DataValidationError("DRAW_DUPLICATE_NUMBERS")
    return sorted(draw)


class Ledger:
    """SQLite ledger with UNIQUE issue keys and immutable prediction/result rows."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS predictions (
            issue TEXT PRIMARY KEY,
            record_json TEXT NOT NULL,
            record_sha256 TEXT NOT NULL,
            algorithm_version TEXT NOT NULL,
            created_utc TEXT NOT NULL,
            record_type TEXT NOT NULL CHECK(record_type='SIMULATION')
        );
        CREATE TABLE IF NOT EXISTS verifications (
            issue TEXT PRIMARY KEY REFERENCES predictions(issue),
            result_json TEXT NOT NULL,
            result_sha256 TEXT NOT NULL,
            verified_utc TEXT NOT NULL,
            record_type TEXT NOT NULL CHECK(record_type='SIMULATION')
        );
        CREATE TABLE IF NOT EXISTS failures (
            failure_id TEXT PRIMARY KEY,
            issue TEXT NOT NULL,
            error_code TEXT NOT NULL,
            detail TEXT NOT NULL,
            created_utc TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS predictions_no_update
        BEFORE UPDATE ON predictions BEGIN SELECT RAISE(ABORT, 'PREDICTION_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS predictions_no_delete
        BEFORE DELETE ON predictions BEGIN SELECT RAISE(ABORT, 'PREDICTION_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS verifications_no_update
        BEFORE UPDATE ON verifications BEGIN SELECT RAISE(ABORT, 'VERIFICATION_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS verifications_no_delete
        BEFORE DELETE ON verifications BEGIN SELECT RAISE(ABORT, 'VERIFICATION_IMMUTABLE'); END;
        """)

    def close(self):
        self.conn.close()

    def add_failure(self, issue: str, error: Exception):
        self.conn.execute(
            "INSERT INTO failures VALUES(?,?,?,?,?)",
            (str(uuid.uuid4()), str(issue), getattr(error, "code", type(error).__name__),
             str(error), utc_now())
        )

    def get_prediction(self, issue: str):
        row = self.conn.execute(
            "SELECT record_json,record_sha256 FROM predictions WHERE issue=?", (str(issue),)
        ).fetchone()
        if row is None:
            return None
        raw = row[0].encode("utf-8")
        if sha256_bytes(raw) != row[1]:
            raise BlindtestError("SAVED_PREDICTION_HASH_MISMATCH")
        return json.loads(row[0]), row[1]

    def save_prediction(self, record: dict):
        if record.get("record_type") != "SIMULATION":
            raise BlindtestError("FORMAL_RECORDS_DISABLED")
        issue = str(record["target_issue"])
        raw = canonical_json(record)
        digest = sha256_bytes(raw)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            exists = self.conn.execute("SELECT 1 FROM predictions WHERE issue=?", (issue,)).fetchone()
            if exists:
                raise DuplicatePrediction(f"PREDICTION_ALREADY_EXISTS:{issue}")
            self.conn.execute(
                "INSERT INTO predictions VALUES(?,?,?,?,?,?)",
                (issue, raw.decode("utf-8"), digest, record["algorithm_version"],
                 record["generated_utc"], "SIMULATION")
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return digest

    def verify_prediction(self, issue: str, source_records: list[dict]):
        saved = self.get_prediction(issue)
        if saved is None:
            error = DataValidationError("PREDICTION_NOT_FOUND")
            self.add_failure(issue, error)
            raise error
        record, prediction_hash = saved

        existing = self.conn.execute("SELECT 1 FROM verifications WHERE issue=?", (str(issue),)).fetchone()
        if existing:
            raise DuplicateVerification(f"VERIFICATION_ALREADY_EXISTS:{issue}")

        try:
            if not isinstance(source_records, list) or len(source_records) == 0:
                raise DataValidationError("DRAW_DATA_MISSING")
            normalized = []
            for item in source_records:
                if item.get("source_type") != "SYNTHETIC_FIXTURE":
                    raise DataValidationError("NON_SIMULATION_SOURCE_BLOCKED")
                if item.get("issue") != str(issue):
                    raise DataValidationError("DRAW_ISSUE_MISMATCH")
                normalized.append(validate_draw(item.get("draw"), str(issue), item.get("issue")))
            if any(draw != normalized[0] for draw in normalized[1:]):
                raise SourceConflictError("OFFICIAL_SOURCE_CONFLICT_SIMULATED")
            draw = normalized[0]
            top11 = record["top11"]
            hits = sorted(set(top11).intersection(draw))
            result = {
                "target_issue": str(issue),
                "record_type": "SIMULATION",
                "prediction_sha256": prediction_hash,
                "draw_numbers": draw,
                "draw_source": "SYNTHETIC_FIXTURE",
                "draw_evidence_sha256": [x["payload_sha256"] for x in source_records],
                "hit_numbers": hits,
                "hit_count": len(hits),
                "verified_utc": utc_now(),
            }
            raw = canonical_json(result)
            result_hash = sha256_bytes(raw)
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                self.conn.execute(
                    "INSERT INTO verifications VALUES(?,?,?,?,?)",
                    (str(issue), raw.decode("utf-8"), result_hash, result["verified_utc"], "SIMULATION")
                )
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
            return result, result_hash
        except (DataValidationError, SourceConflictError) as error:
            self.add_failure(issue, error)
            raise

    def stats(self):
        prediction_count = self.conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
        verification_rows = self.conn.execute(
            "SELECT result_json FROM verifications ORDER BY issue"
        ).fetchall()
        hits = [json.loads(row[0])["hit_count"] for row in verification_rows]
        distribution = {str(k): sum(1 for h in hits if h == k) for k in range(12)}
        n = len(hits)
        failures = self.conn.execute("SELECT COUNT(*) FROM failures").fetchone()[0]
        return {
            "generated_prediction_periods": prediction_count,
            "verified_periods": n,
            "average_hit_count": (sum(hits) / n) if n else None,
            "hit_count_distribution_0_to_11": distribution,
            "rate_at_least_4": (sum(h >= 4 for h in hits) / n) if n else None,
            "rate_at_least_5": (sum(h >= 5 for h in hits) / n) if n else None,
            "rate_at_least_6": (sum(h >= 6 for h in hits) / n) if n else None,
            "rate_at_least_7": (sum(h >= 7 for h in hits) / n) if n else None,
            "unverified_periods": prediction_count - n,
            "data_exception_and_failure_events": failures,
            "record_type": "SIMULATION_ONLY",
            "formal_prediction_records": 0,
            "formal_blindtest_N": 0,
        }


def make_synthetic_source(issue: str, draw: list[int], source_name: str):
    payload = canonical_json({"issue": issue, "draw": draw, "source": source_name})
    return {
        "source_type": "SYNTHETIC_FIXTURE",
        "source_name": source_name,
        "issue": issue,
        "draw": draw,
        "payload_sha256": sha256_bytes(payload),
    }


def fetch_official_draw_readonly(project_root: Path, issue: str, timeout: int = 20):
    """Fetch and validate one real CWL draw using the existing official adapter.

    This function is intentionally not called by the simulation suite. In the
    current environment the official endpoint previously returned HTTP 403.
    It never falls back to a third-party or synthetic source.
    """
    adapter_dir = str(Path(project_root) / "m2_03_pre")
    if adapter_dir not in sys.path:
        sys.path.insert(0, adapter_dir)
    try:
        from official_data_adapter import fetch_raw, parse_kl8_payload
        url, raw, payload = fetch_raw(timeout=timeout)
        rows = parse_kl8_payload(payload)
        matches = [row for row in rows if str(row["issue"]) == str(issue)]
        if len(matches) != 1:
            raise DataValidationError("OFFICIAL_TARGET_ISSUE_MISSING_OR_AMBIGUOUS")
        draw = validate_draw(matches[0]["numbers"], str(issue), str(matches[0]["issue"]))
        return {
            "issue": str(issue),
            "draw_numbers": draw,
            "source": "CHINA_WELFARE_LOTTERY_OFFICIAL_CWL",
            "source_url": url,
            "raw_response_sha256": sha256_bytes(raw),
            "fetched_utc": utc_now(),
        }
    except Exception:
        # Preserve the source/parser error; no fallback or record write occurs.
        raise


def run_simulation_suite(project_root: Path):
    project_root = Path(project_root)
    p2_zip = project_root / "inputs/R2-F11-REBUILT-V2.0-P2-2.zip"
    p2_hash = verify_p2_archive(p2_zip)
    run_id = str(uuid.uuid4())
    run_dir = project_root / "m2_03_phase4" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    db_path = project_root / "m2_03_phase4" / "data" / "simulation_ledger.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    issue = str(990000000 + int(run_id.replace("-", "")[:8], 16) % 90000000)
    history = [
        {"issue": issue[:-1] + str((int(issue[-1]) - 2) % 10), "date": "2099-01-01", "draw": list(range(1, 21))},
        {"issue": issue[:-1] + str((int(issue[-1]) - 1) % 10), "date": "2099-01-02", "draw": list(range(11, 31))},
    ]
    # Use a strictly increasing synthetic target, independent of any real issue calendar.
    history[0]["issue"] = str(int(issue) - 2)
    history[1]["issue"] = str(int(issue) - 1)

    test_results = []
    def test(name, fn):
        try:
            detail = fn()
            test_results.append({"test": name, "status": "PASS", "detail": str(detail)})
            return detail
        except Exception as exc:
            test_results.append({"test": name, "status": "FAIL", "detail": f"{type(exc).__name__}: {exc}"})
            raise

    with TemporaryDirectory(prefix="r2f11-p2-") as temp:
        score_next = load_frozen_scorer(p2_zip, Path(temp))
        scored = score_next(history, issue)
    top11 = scored["top11"]
    test("T00_P2_hash_and_zip_integrity", lambda: p2_hash)
    test("T01_frozen_P2_Top11_generation", lambda: top11 if len(top11) == 11 and len(set(top11)) == 11 else (_ for _ in ()).throw(AssertionError("Top11 invalid")))

    ledger = Ledger(db_path)
    baseline_stats = ledger.stats()
    prediction = {
        "target_issue": issue,
        "record_type": "SIMULATION",
        "algorithm_version": ALGORITHM_VERSION,
        "p2_archive_sha256": p2_hash,
        "parameters": scored["parameters"],
        "generated_utc": utc_now(),
        "history_fixture_sha256": sha256_bytes(canonical_json(history)),
        "scores": {str(k): scored["scores"][k] for k in range(1, 81)},
        "ranking": scored["ranking"],
        "top11": top11,
    }
    def save_once():
        digest = ledger.save_prediction(prediction)
        return {"issue": issue, "prediction_sha256": digest, "top11": top11}
    test("T02_save_prediction_record", save_once)

    def duplicate_prediction():
        try:
            ledger.save_prediction(prediction)
        except DuplicatePrediction:
            return "duplicate issue rejected; existing row unchanged"
        raise AssertionError("duplicate prediction was accepted")
    test("T03_duplicate_prediction_blocked", duplicate_prediction)

    saved_before = ledger.get_prediction(issue)
    assert saved_before is not None
    top_set = set(top11)
    remaining = [n for n in range(1, 81) if n not in top_set]
    synthetic_draw = sorted(top11[:6] + remaining[:14])
    src_a = make_synthetic_source(issue, synthetic_draw, "SYNTHETIC_MIRROR_A")
    src_b = make_synthetic_source(issue, synthetic_draw, "SYNTHETIC_MIRROR_B")

    def normal_verify():
        result, digest = ledger.verify_prediction(issue, [src_a, src_b])
        assert len(result["draw_numbers"]) == 20
        assert result["hit_count"] == 6
        return {"hit_count": result["hit_count"], "hit_numbers": result["hit_numbers"], "result_sha256": digest}
    test("T04_normal_draw_verification", normal_verify)

    def duplicate_verify():
        try:
            ledger.verify_prediction(issue, [src_a, src_b])
        except DuplicateVerification:
            return "duplicate verification rejected; cumulative count remains one"
        raise AssertionError("duplicate verification was accepted")
    test("T05_duplicate_verification_not_double_counted", duplicate_verify)

    def missing_draw():
        try:
            ledger.verify_prediction(str(int(issue) + 1), [])
        except DataValidationError as exc:
            assert str(exc) == "PREDICTION_NOT_FOUND"
            return str(exc)
        raise AssertionError("missing prediction/source did not stop")
    test("T06_missing_draw_or_prediction_fail_closed", missing_draw)

    def duplicate_numbers():
        bad = synthetic_draw[:-1] + [synthetic_draw[0]]
        try:
            validate_draw(bad, issue, issue)
        except DataValidationError as exc:
            assert str(exc) == "DRAW_DUPLICATE_NUMBERS"
            return str(exc)
        raise AssertionError("duplicate draw number accepted")
    test("T07_duplicate_draw_number_rejected", duplicate_numbers)

    def out_of_range():
        bad = list(range(1, 20)) + [81]
        try:
            validate_draw(bad, issue, issue)
        except DataValidationError as exc:
            assert str(exc) == "DRAW_NUMBER_OUT_OF_RANGE_OR_NOT_INTEGER"
            return str(exc)
        raise AssertionError("out-of-range number accepted")
    test("T08_out_of_range_draw_rejected", out_of_range)

    def source_conflict():
        conflicting = sorted(synthetic_draw)
        replacement = next(n for n in range(1, 81) if n not in conflicting)
        conflicting[-1] = replacement
        try:
            ledger.verify_prediction(str(int(issue) + 2), [
                make_synthetic_source(str(int(issue) + 2), synthetic_draw, "SYNTHETIC_MIRROR_A"),
                make_synthetic_source(str(int(issue) + 2), conflicting, "SYNTHETIC_MIRROR_B"),
            ])
        except DataValidationError:
            # The conflict target has no prediction; create one solely to exercise the source conflict path.
            pass
        conflict_issue = str(int(issue) + 3)
        conflict_prediction = dict(prediction)
        conflict_prediction["target_issue"] = conflict_issue
        conflict_prediction["generated_utc"] = utc_now()
        ledger.save_prediction(conflict_prediction)
        try:
            ledger.verify_prediction(conflict_issue, [
                make_synthetic_source(conflict_issue, synthetic_draw, "SYNTHETIC_MIRROR_A"),
                make_synthetic_source(conflict_issue, conflicting, "SYNTHETIC_MIRROR_B"),
            ])
        except SourceConflictError as exc:
            return str(exc)
        raise AssertionError("conflicting sources were accepted")
    test("T09_source_conflict_stops_verification", source_conflict)

    def failed_retry_preserves_prediction():
        retry_issue = str(int(issue) + 4)
        retry_prediction = dict(prediction)
        retry_prediction["target_issue"] = retry_issue
        retry_prediction["generated_utc"] = utc_now()
        ledger.save_prediction(retry_prediction)
        original = ledger.get_prediction(retry_issue)
        try:
            ledger.verify_prediction(retry_issue, [])
        except DataValidationError:
            pass
        else:
            raise AssertionError("missing source did not fail")
        after_failure = ledger.get_prediction(retry_issue)
        assert original == after_failure
        retry_src = [
            make_synthetic_source(retry_issue, synthetic_draw, "SYNTHETIC_MIRROR_A"),
            make_synthetic_source(retry_issue, synthetic_draw, "SYNTHETIC_MIRROR_B"),
        ]
        result, _ = ledger.verify_prediction(retry_issue, retry_src)
        assert result["hit_count"] == 6
        assert ledger.get_prediction(retry_issue) == original
        return {"retry": "successful", "prediction_sha256_unchanged": True}
    test("T10_failed_verification_retry_keeps_prediction_immutable", failed_retry_preserves_prediction)

    def immutable_guards():
        try:
            ledger.conn.execute("UPDATE predictions SET record_json='{}' WHERE issue=?", (issue,))
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("prediction update trigger failed")
        try:
            ledger.conn.execute("DELETE FROM verifications WHERE issue=?", (issue,))
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("verification delete trigger failed")
        return "SQL triggers rejected prediction UPDATE and verification DELETE"
    test("T11_immutable_record_guards", immutable_guards)

    def cumulative_stats():
        stats = ledger.stats()
        assert stats["generated_prediction_periods"] == baseline_stats["generated_prediction_periods"] + 3
        assert stats["verified_periods"] == baseline_stats["verified_periods"] + 2
        assert stats["unverified_periods"] == baseline_stats["unverified_periods"] + 1
        assert stats["average_hit_count"] == 6.0
        assert stats["hit_count_distribution_0_to_11"]["6"] == stats["verified_periods"]
        assert stats["formal_prediction_records"] == 0 and stats["formal_blindtest_N"] == 0
        return stats
    stats = test("T12_cumulative_statistics", cumulative_stats)

    prediction_sample = ledger.get_prediction(issue)[0]
    verification_sample = json.loads(ledger.conn.execute(
        "SELECT result_json FROM verifications WHERE issue=?", (issue,)
    ).fetchone()[0])
    ledger.close()
    # Snapshot the persistent project ledger into this run's evidence bundle.
    shutil.copy2(db_path, run_dir / "simulation_ledger_snapshot.sqlite3")

    def restart_readback():
        child = (
            "import sqlite3,json,sys; "
            "c=sqlite3.connect(sys.argv[1]); "
            "p=c.execute('SELECT record_json,record_sha256 FROM predictions WHERE issue=?',(sys.argv[2],)).fetchone(); "
            "v=c.execute('SELECT result_json,result_sha256 FROM verifications WHERE issue=?',(sys.argv[2],)).fetchone(); "
            "assert p and v; "
            "import hashlib; "
            "assert hashlib.sha256(p[0].encode()).hexdigest()==p[1]; "
            "assert hashlib.sha256(v[0].encode()).hexdigest()==v[1]; "
            "print('RESTART_READBACK_PASS')"
        )
        proc = subprocess.run([sys.executable, "-c", child, str(db_path), issue],
                              capture_output=True, text=True, check=True)
        return proc.stdout.strip()
    test("T13_process_restart_persistent_readback", restart_readback)

    log = {
        "task": "R2-F11-M2-03-PHASE4",
        "mode": "SIMULATION_ONLY",
        "run_id": run_id,
        "target_issue": issue,
        "p2_archive_sha256": p2_hash,
        "test_results": test_results,
        "test_count": len(test_results),
        "passed": sum(x["status"] == "PASS" for x in test_results),
        "failed": sum(x["status"] == "FAIL" for x in test_results),
        "prediction_sample": prediction_sample,
        "verification_sample": verification_sample,
        "cumulative_statistics": stats,
        "formal_prediction_records": 0,
        "formal_blindtest_N": 0,
        "official_draw_fetch": "NOT RUN - all draw inputs are fictional fixtures",
        "scheduler": "NOT CONFIGURED - formal blind test remains unauthorized",
        "cloud_storage": "NOT USED",
        "fees_usd": 0,
    }
    log_path = run_dir / "SIMULATION_RUN_LOG.json"
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run_dir / "PREDICTION_SAMPLE.json").write_text(
        json.dumps(prediction_sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run_dir / "VERIFICATION_SAMPLE.json").write_text(
        json.dumps(verification_sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run_dir / "CUMULATIVE_STATISTICS.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest = {}
    for path in sorted(run_dir.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS.json":
            manifest[path.name] = sha256_bytes(path.read_bytes())
    (run_dir / "SHA256SUMS.json").write_text(
        json.dumps({"algorithm": "SHA-256", "files": manifest}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    if log["failed"] != 0 or log["passed"] != 14:
        raise AssertionError(f"SIMULATION_SUITE_NOT_PASS:{log['passed']}/{log['test_count']}")
    return log_path, log, run_dir
