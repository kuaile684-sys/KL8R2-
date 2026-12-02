"""PHASE5 formal blind-test ledger. Formal records are disabled until every P0 gate is PASS."""
from __future__ import annotations
import hashlib, json, sqlite3, uuid
from pathlib import Path
from datetime import datetime, timezone

EXPECTED_P2_SHA256 = "8e32c1bb2d9819caebf09fa07822c9820fd1f565c472a5e05f030d25f6044808"
ALGORITHM_VERSION = "R2-F11 V2.0-P2"
REQUIRED_P0 = (
    "p2_hash", "phase4_code_version", "ledger_isolation", "unique_issue",
    "prediction_immutable", "official_data_access", "official_data_validation",
    "source_conflict_guard", "scheduled_run", "failure_retry_idempotency",
    "restart_persistence",
)

class GateBlocked(RuntimeError): pass
class DuplicatePrediction(RuntimeError): pass
class DuplicateVerification(RuntimeError): pass
class LedgerIntegrityError(RuntimeError): pass
class OfficialDataError(RuntimeError): pass

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")

def canonical_json(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")

def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()

def validate_p0_gate(gate_manifest):
    checks=gate_manifest.get("p0_checks",{})
    missing=[k for k in REQUIRED_P0 if checks.get(k)!="PASS"]
    if missing:
        raise GateBlocked("P0_NOT_ALL_PASS:"+",".join(missing))
    if gate_manifest.get("formal_launch_authorized") is not True:
        raise GateBlocked("FORMAL_LAUNCH_AUTHORIZATION_MISSING")
    return True

def validate_top11(top11):
    if not isinstance(top11,list) or len(top11)!=11:
        raise ValueError("TOP11_COUNT_INVALID")
    if any(type(n) is not int or n<1 or n>80 for n in top11):
        raise ValueError("TOP11_NUMBER_INVALID")
    if len(set(top11))!=11:
        raise ValueError("TOP11_DUPLICATE")

class FormalLedger:
    def __init__(self, db_path: Path, test_mode=False):
        self.db_path=Path(db_path)
        self.test_mode=bool(test_mode)
        self.db_path.parent.mkdir(parents=True,exist_ok=True)
        self.conn=sqlite3.connect(str(self.db_path),timeout=30,isolation_level=None)
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS predictions(
            issue TEXT PRIMARY KEY,
            record_json TEXT NOT NULL,
            record_sha256 TEXT NOT NULL,
            algorithm_version TEXT NOT NULL,
            p2_sha256 TEXT NOT NULL,
            generated_utc TEXT NOT NULL,
            record_type TEXT NOT NULL CHECK(record_type IN ('FORMAL','FORMAL_TEST_FIXTURE'))
        );
        CREATE TABLE IF NOT EXISTS verifications(
            issue TEXT PRIMARY KEY REFERENCES predictions(issue),
            result_json TEXT NOT NULL,
            result_sha256 TEXT NOT NULL,
            verified_utc TEXT NOT NULL,
            hit_count INTEGER NOT NULL CHECK(hit_count BETWEEN 0 AND 11),
            record_type TEXT NOT NULL CHECK(record_type IN ('FORMAL','FORMAL_TEST_FIXTURE'))
        );
        CREATE TABLE IF NOT EXISTS failures(
            failure_id TEXT PRIMARY KEY,
            issue TEXT NOT NULL,
            failure_type TEXT NOT NULL,
            error_code TEXT NOT NULL,
            detail TEXT NOT NULL,
            created_utc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS run_events(
            event_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            event_json TEXT NOT NULL,
            created_utc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS run_ids(
            run_id TEXT PRIMARY KEY,
            first_seen_utc TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS predictions_no_update
        BEFORE UPDATE ON predictions BEGIN SELECT RAISE(ABORT,'PREDICTION_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS predictions_no_delete
        BEFORE DELETE ON predictions BEGIN SELECT RAISE(ABORT,'PREDICTION_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS verifications_no_update
        BEFORE UPDATE ON verifications BEGIN SELECT RAISE(ABORT,'VERIFICATION_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS verifications_no_delete
        BEFORE DELETE ON verifications BEGIN SELECT RAISE(ABORT,'VERIFICATION_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS failures_no_update
        BEFORE UPDATE ON failures BEGIN SELECT RAISE(ABORT,'FAILURE_EVENT_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS failures_no_delete
        BEFORE DELETE ON failures BEGIN SELECT RAISE(ABORT,'FAILURE_EVENT_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS run_events_no_update
        BEFORE UPDATE ON run_events BEGIN SELECT RAISE(ABORT,'RUN_EVENT_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS run_events_no_delete
        BEFORE DELETE ON run_events BEGIN SELECT RAISE(ABORT,'RUN_EVENT_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS run_ids_no_update
        BEFORE UPDATE ON run_ids BEGIN SELECT RAISE(ABORT,'RUN_ID_IMMUTABLE'); END;
        CREATE TRIGGER IF NOT EXISTS run_ids_no_delete
        BEFORE DELETE ON run_ids BEGIN SELECT RAISE(ABORT,'RUN_ID_IMMUTABLE'); END;
        """)

    def close(self):
        try:
            self.conn.execute("PRAGMA wal_checkpoint(FULL)")
        finally:
            self.conn.close()

    def register_run(self, run_id, event_type, event_payload):
        raw=canonical_json(event_payload)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute("INSERT INTO run_ids VALUES(?,?)",(str(run_id),utc_now()))
            self.conn.execute("INSERT INTO run_events VALUES(?,?,?,?,?)",
                (str(uuid.uuid4()),str(run_id),str(event_type),raw.decode("utf-8"),utc_now()))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def record_failure(self, issue, failure_type, error):
        code=getattr(error,"code",type(error).__name__)
        self.conn.execute("INSERT INTO failures VALUES(?,?,?,?,?,?)",
            (str(uuid.uuid4()),str(issue),str(failure_type),str(code),str(error),utc_now()))

    def get_prediction(self, issue):
        row=self.conn.execute("SELECT record_json,record_sha256 FROM predictions WHERE issue=?",(str(issue),)).fetchone()
        if row is None: return None
        raw=row[0].encode("utf-8")
        if sha256_bytes(raw)!=row[1]: raise LedgerIntegrityError("PREDICTION_HASH_MISMATCH")
        return json.loads(row[0]),row[1]

    def save_prediction(self, record, gate_manifest):
        validate_p0_gate(gate_manifest)
        expected_type="FORMAL_TEST_FIXTURE" if self.test_mode else "FORMAL"
        if record.get("record_type")!=expected_type:
            raise GateBlocked("RECORD_TYPE_NOT_ALLOWED")
        if record.get("algorithm_version")!=ALGORITHM_VERSION:
            raise GateBlocked("ALGORITHM_VERSION_MISMATCH")
        if record.get("p2_archive_sha256")!=EXPECTED_P2_SHA256:
            raise GateBlocked("P2_HASH_MISMATCH")
        validate_top11(record.get("top11"))
        if len(record.get("scores",{}))!=80 or len(record.get("ranking",[]))!=80:
            raise ValueError("FULL_80_SCORE_AND_RANK_REQUIRED")
        params=record.get("parameters",{})
        if params.get("S")!=20 or float(params.get("PRIOR"))!=0.25:
            raise GateBlocked("FROZEN_PARAMETERS_MISMATCH")
        issue=str(record.get("target_issue",""))
        if not issue: raise ValueError("TARGET_ISSUE_MISSING")
        p1=gate_manifest.get("p1",{})
        if p1.get("target_issue")!=issue or p1.get("draw_status")!="NOT_DRAWN":
            raise GateBlocked("P1_TARGET_NOT_CONFIRMED_UNDRAWN")
        if p1.get("latest_draw_status")!="CROSS_VERIFIED":
            raise GateBlocked("LATEST_OFFICIAL_DRAW_NOT_CROSS_VERIFIED")
        latest_sources=p1.get("latest_draw_sources")
        if not isinstance(latest_sources,list) or len({x.get("source_id") for x in latest_sources if x.get("source_type")=="OFFICIAL" and x.get("issue")==str(p1.get("latest_drawn_issue")) and len(str(x.get("raw_response_sha256","")))==64})<2:
            raise GateBlocked("LATEST_DRAW_TWO_SOURCE_EVIDENCE_REQUIRED")
        if not p1.get("official_issue_state_sha256"):
            raise GateBlocked("OFFICIAL_ISSUE_STATE_EVIDENCE_MISSING")
        if p1.get("target_issue_confirmation_status")!="OFFICIAL":
            raise GateBlocked("TARGET_ISSUE_NOT_OFFICIALLY_CONFIRMED")
        target_evidence=p1.get("target_issue_source_evidence")
        if not isinstance(target_evidence,dict) or target_evidence.get("source_type")!="OFFICIAL":
            raise GateBlocked("OFFICIAL_TARGET_ISSUE_EVIDENCE_MISSING")
        if target_evidence.get("source_id") not in {"shanghai_fucai","guangxi_fucai","zhejiang_fucai","cwl_national"}:
            raise GateBlocked("TARGET_ISSUE_SOURCE_NOT_REGISTERED")
        if target_evidence.get("issue")!=issue or target_evidence.get("status")!="NOT_DRAWN":
            raise GateBlocked("TARGET_ISSUE_OFFICIAL_STATUS_MISMATCH")
        if len(str(target_evidence.get("raw_response_sha256","")))!=64:
            raise GateBlocked("TARGET_ISSUE_RAW_EVIDENCE_HASH_MISSING")
        raw=canonical_json(record); digest=sha256_bytes(raw)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if self.conn.execute("SELECT 1 FROM predictions WHERE issue=?",(issue,)).fetchone():
                raise DuplicatePrediction("PREDICTION_ALREADY_EXISTS:"+issue)
            self.conn.execute("INSERT INTO predictions VALUES(?,?,?,?,?,?,?)",
                (issue,raw.decode("utf-8"),digest,ALGORITHM_VERSION,EXPECTED_P2_SHA256,
                 record["generated_utc"],expected_type))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return digest

    def verify_prediction(self, issue, source_records):
        issue=str(issue)
        saved=self.get_prediction(issue)
        if saved is None:
            error=OfficialDataError("PREDICTION_NOT_FOUND")
            self.record_failure(issue,"VERIFICATION",error)
            raise error
        record,pred_hash=saved
        if self.conn.execute("SELECT 1 FROM verifications WHERE issue=?",(issue,)).fetchone():
            raise DuplicateVerification("VERIFICATION_ALREADY_EXISTS:"+issue)
        try:
            if not isinstance(source_records,list) or len(source_records)<2:
                raise OfficialDataError("TWO_OFFICIAL_SOURCES_REQUIRED")
            normalized=[]
            for item in source_records:
                if item.get("source_type")!="OFFICIAL":
                    raise OfficialDataError("NON_OFFICIAL_SOURCE_BLOCKED")
                if item.get("issue")!=issue:
                    raise OfficialDataError("DRAW_ISSUE_MISMATCH")
                if item.get("source_id") not in {"shanghai_fucai","guangxi_fucai","zhejiang_fucai","cwl_national"}:
                    raise OfficialDataError("SOURCE_NOT_REGISTERED")
                if len(str(item.get("raw_response_sha256","")))!=64:
                    raise OfficialDataError("RAW_SOURCE_HASH_MISSING")
                draw=item.get("numbers")
                if not isinstance(draw,list) or len(draw)!=20:
                    raise OfficialDataError("DRAW_MUST_CONTAIN_20_NUMBERS")
                if any(type(n) is not int or n<1 or n>80 for n in draw) or len(set(draw))!=20:
                    raise OfficialDataError("DRAW_NUMBERS_INVALID")
                if not item.get("draw_date"):
                    raise OfficialDataError("DRAW_DATE_MISSING")
                normalized.append((item["draw_date"],tuple(sorted(draw))))
            if len(set(normalized))!=1:
                raise OfficialDataError("OFFICIAL_SOURCE_CONFLICT")
            draw=list(normalized[0][1])
            hits=sorted(set(record["top11"]) & set(draw))
            result={"target_issue":issue,"record_type":record["record_type"],
                "prediction_sha256":pred_hash,"draw_date":normalized[0][0],
                "draw_numbers":draw,"source_evidence":[
                    {"source_id":x["source_id"],"source_url":x.get("source_url"),
                     "raw_response_sha256":x["raw_response_sha256"],
                     "retrieved_utc":x.get("retrieved_utc")} for x in source_records],
                "hit_numbers":hits,"hit_count":len(hits),"verified_utc":utc_now()}
            raw=canonical_json(result); digest=sha256_bytes(raw)
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                self.conn.execute("INSERT INTO verifications VALUES(?,?,?,?,?,?)",
                    (issue,raw.decode("utf-8"),digest,result["verified_utc"],len(hits),record["record_type"]))
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
            return result,digest
        except Exception as error:
            self.record_failure(issue,"DATA_OR_VERIFICATION",error)
            raise

    def stats(self):
        pred=self.conn.execute("SELECT COUNT(*) FROM predictions WHERE record_type='FORMAL'").fetchone()[0]
        rows=self.conn.execute("SELECT hit_count FROM verifications WHERE record_type='FORMAL' ORDER BY issue").fetchall()
        hits=[r[0] for r in rows]; n=len(hits)
        fail_data=self.conn.execute("SELECT COUNT(*) FROM failures WHERE failure_type IN ('DATA_FETCH','DATA_OR_VERIFICATION')").fetchone()[0]
        fail_run=self.conn.execute("SELECT COUNT(*) FROM failures WHERE failure_type='RUN_FAILED'").fetchone()[0]
        dist={str(k):sum(1 for h in hits if h==k) for k in range(12)}
        return {"formal_prediction_periods":pred,"verified_periods":n,"pending_verification_periods":pred-n,
            "mean_hit_count":sum(hits)/n if n else None,"hit_count_distribution_0_to_11":dist,
            "rate_at_least_4":sum(h>=4 for h in hits)/n if n else None,
            "rate_at_least_5":sum(h>=5 for h in hits)/n if n else None,
            "rate_at_least_6":sum(h>=6 for h in hits)/n if n else None,
            "rate_at_least_7":sum(h>=7 for h in hits)/n if n else None,
            "data_fetch_or_verification_failures":fail_data,"run_failures":fail_run,
            "formal_blindtest_N":n}
