"""Guarded formal prediction runner. It cannot score a real target unless all P0 gates pass."""
from __future__ import annotations
import csv, json, tempfile, uuid
from pathlib import Path
from datetime import datetime, timezone
from m2_03_phase4.blindtest_system import verify_p2_archive, load_frozen_scorer
from m2_03_phase5.formal_ledger import (
    FormalLedger, GateBlocked, EXPECTED_P2_SHA256, ALGORITHM_VERSION,
    validate_p0_gate, canonical_json, sha256_bytes, utc_now
)

def load_history(path: Path):
    rows=[]
    with Path(path).open("r",encoding="utf-8",newline="") as f:
        for row in csv.DictReader(f):
            numbers=[int(x) for x in row["numbers"].split(";") if x]
            rows.append({"issue":row["issue"],"date":row["date"],"draw":numbers})
    if len(rows)<2: raise GateBlocked("HISTORY_TOO_SHORT")
    return rows

def generate_formal_prediction(project_root: Path, p0_gate: dict, p1_state: dict, run_id: str|None=None):
    """Generate one formal Top11 only after all gates and the target's not-drawn state are proven."""
    project_root=Path(project_root)
    validate_p0_gate(p0_gate)
    if p0_gate.get("p1")!=p1_state:
        raise GateBlocked("P1_STATE_NOT_BOUND_TO_P0_GATE")
    if p1_state.get("draw_status")!="NOT_DRAWN":
        raise GateBlocked("TARGET_NOT_CONFIRMED_UNDRAWN")
    if p1_state.get("latest_draw_status")!="CROSS_VERIFIED":
        raise GateBlocked("LATEST_OFFICIAL_DRAW_NOT_CROSS_VERIFIED")
    latest_sources=p1_state.get("latest_draw_sources")
    if not isinstance(latest_sources,list) or len({x.get("source_id") for x in latest_sources if x.get("source_type")=="OFFICIAL" and x.get("issue")==str(p1_state.get("latest_drawn_issue")) and len(str(x.get("raw_response_sha256","")))==64})<2:
        raise GateBlocked("LATEST_DRAW_TWO_SOURCE_EVIDENCE_REQUIRED")
    if p1_state.get("target_issue_confirmation_status")!="OFFICIAL":
        raise GateBlocked("TARGET_ISSUE_NOT_OFFICIALLY_CONFIRMED")
    target_evidence=p1_state.get("target_issue_source_evidence",{})
    if target_evidence.get("source_type")!="OFFICIAL" or target_evidence.get("issue")!=str(p1_state.get("target_issue")) or target_evidence.get("status")!="NOT_DRAWN":
        raise GateBlocked("OFFICIAL_TARGET_ISSUE_EVIDENCE_INVALID")
    if len(str(target_evidence.get("raw_response_sha256","")))!=64:
        raise GateBlocked("OFFICIAL_TARGET_ISSUE_RAW_HASH_MISSING")
    target_issue=str(p1_state.get("target_issue",""))
    latest_issue=str(p1_state.get("latest_drawn_issue",""))
    if not target_issue or not latest_issue or int(target_issue)<=int(latest_issue):
        raise GateBlocked("TARGET_ISSUE_NOT_AFTER_LATEST_OFFICIAL_DRAW")
    issue_state_hash=sha256_bytes(canonical_json({k:v for k,v in p1_state.items() if k!="official_issue_state_sha256"}))
    if p1_state.get("official_issue_state_sha256")!=issue_state_hash:
        raise GateBlocked("OFFICIAL_ISSUE_STATE_HASH_MISMATCH")
    history_path=project_root / f"m2_03_phase5/data/official_history_through_{latest_issue}.csv"
    if not history_path.exists(): raise GateBlocked("OFFICIAL_HISTORY_FILE_MISSING")
    history_hash=sha256_bytes(history_path.read_bytes())
    history=load_history(history_path)
    if str(history[-1]["issue"])!=latest_issue:
        raise GateBlocked("HISTORY_LATEST_ISSUE_MISMATCH")
    p2_zip=project_root/"inputs/R2-F11-REBUILT-V2.0-P2-2.zip"
    p2_hash=verify_p2_archive(p2_zip)
    if p2_hash!=EXPECTED_P2_SHA256: raise GateBlocked("P2_HASH_MISMATCH")
    run_id=run_id or str(uuid.uuid4())
    db_path=project_root/"m2_03_phase5/data/formal_ledger.sqlite3"
    ledger=FormalLedger(db_path)
    try:
        ledger.register_run(run_id,"FORMAL_PREDICTION_RUN_STARTED",{
            "target_issue":target_issue,"started_utc":utc_now(),"p2_archive_sha256":p2_hash,
            "history_sha256":history_hash,"run_mode":"FORMAL"})
        with tempfile.TemporaryDirectory(prefix="r2f11-formal-p2-") as td:
            score_next=load_frozen_scorer(p2_zip,Path(td))
            scored=score_next(history,target_issue)
        if scored.get("target_issue")!=int(target_issue):
            raise GateBlocked("P2_TARGET_ISSUE_MISMATCH")
        record={
            "target_issue":target_issue,
            "record_type":"FORMAL",
            "algorithm_version":ALGORITHM_VERSION,
            "p2_archive_sha256":p2_hash,
            "parameters":scored["parameters"],
            "generated_utc":utc_now(),
            "history_sha256":history_hash,
            "history_last_issue":latest_issue,
            "official_issue_state_sha256":issue_state_hash,
            "official_source_evidence":p1_state.get("sources",[]),
            "scores":{str(k):float(scored["scores"][k]) for k in range(1,81)},
            "ranking":[int(x) for x in scored["ranking"]],
            "top11":[int(x) for x in scored["top11"]]
        }
        digest=ledger.save_prediction(record,p0_gate)
        saved=ledger.get_prediction(target_issue)
        if saved is None or saved[1]!=digest or saved[0]!=record:
            raise GateBlocked("PREDICTION_READBACK_MISMATCH")
        ledger.conn.execute("INSERT INTO run_events VALUES(?,?,?,?,?)",(
            str(uuid.uuid4()),run_id,"FORMAL_PREDICTION_SAVED",
            canonical_json({"issue":target_issue,"prediction_sha256":digest,"top11":record["top11"]}).decode("utf-8"),
            utc_now()))
        return {"status":"PASS","target_issue":target_issue,"prediction_sha256":digest,
                "top11":record["top11"],"generated_utc":record["generated_utc"],
                "formal_prediction_records":ledger.stats()["formal_prediction_periods"]}
    except Exception as exc:
        try:
            ledger.record_failure(target_issue,"RUN_FAILED",exc)
            ledger.conn.execute("INSERT INTO run_events VALUES(?,?,?,?,?)",(
                str(uuid.uuid4()),run_id,"FORMAL_PREDICTION_RUN_FAILED",
                canonical_json({"issue":target_issue,"error":type(exc).__name__+": "+str(exc)}).decode("utf-8"),
                utc_now()))
        except Exception:
            pass
        raise
    finally:
        ledger.close()
