import tempfile, sqlite3
from pathlib import Path
from m2_03_phase5.formal_ledger import *

passed=[]
def check(name,fn):
    fn()
    passed.append(name)
def expect(exc,fn):
    try:
        fn()
    except exc:
        return
    raise AssertionError("Expected "+exc.__name__)
def gate(issue="2026323"):
    return {
        "formal_launch_authorized": True,
        "p0_checks": {k:"PASS" for k in REQUIRED_P0},
        "p1": {
            "target_issue": issue,
            "draw_status": "NOT_DRAWN",
            "latest_drawn_issue": "2026322",
            "latest_draw_status": "CROSS_VERIFIED",
            "latest_draw_sources": [
                {"source_type":"OFFICIAL","source_id":"shanghai_fucai","issue":"2026322","raw_response_sha256":"e"*64},
                {"source_type":"OFFICIAL","source_id":"guangxi_fucai","issue":"2026322","raw_response_sha256":"f"*64}
            ],
            "official_issue_state_sha256": "a"*64,
            "target_issue_confirmation_status": "OFFICIAL",
            "target_issue_source_evidence": {
                "source_type":"OFFICIAL","source_id":"shanghai_fucai",
                "issue":issue,"status":"NOT_DRAWN","raw_response_sha256":"d"*64,
                "test_fixture":True
            }
        }
    }
def record(issue="2026323"):
    return {
        "target_issue": issue,
        "record_type": "FORMAL_TEST_FIXTURE",
        "algorithm_version": ALGORITHM_VERSION,
        "p2_archive_sha256": EXPECTED_P2_SHA256,
        "parameters": {"S":20,"PRIOR":0.25},
        "generated_utc": utc_now(),
        "scores": {str(i):0.1 for i in range(1,81)},
        "ranking": list(range(1,81)),
        "top11": list(range(1,12))
    }
def sources(issue="2026323", conflict=False):
    nums=list(range(1,21))
    other=list(range(2,22)) if conflict else nums
    return [
        {"source_type":"OFFICIAL","source_id":"shanghai_fucai","issue":issue,
         "draw_date":"2026-12-03","numbers":nums,"raw_response_sha256":"b"*64},
        {"source_type":"OFFICIAL","source_id":"guangxi_fucai","issue":issue,
         "draw_date":"2026-12-03","numbers":other,"raw_response_sha256":"c"*64}
    ]

with tempfile.TemporaryDirectory() as td:
    db=Path(td)/"formal_test.sqlite3"
    l=FormalLedger(db,test_mode=True)
    check("T01_p0_gate_fail_closed",lambda:expect(GateBlocked,lambda:l.save_prediction(record(),{"p0_checks":{}})))
    badp1=gate()
    badp1["p1"]["draw_status"]="DRAWN"
    check("T02_drawn_target_blocked",lambda:expect(GateBlocked,lambda:l.save_prediction(record(),badp1)))
    badp2=record()
    badp2["p2_archive_sha256"]="0"*64
    check("T03_p2_hash_mismatch_blocked",lambda:expect(GateBlocked,lambda:l.save_prediction(badp2,gate())))
    bad_target=gate()
    bad_target["p1"]["target_issue_confirmation_status"]="INFERRED"
    check("T04_unconfirmed_target_issue_blocked",lambda:expect(GateBlocked,lambda:l.save_prediction(record(),bad_target)))
    check("T05_unique_issue_first_write",lambda:l.save_prediction(record(),gate()))
    check("T06_duplicate_issue_blocked",lambda:expect(DuplicatePrediction,lambda:l.save_prediction(record(),gate())))
    check("T07_prediction_update_blocked",lambda:expect(sqlite3.IntegrityError,lambda:l.conn.execute("UPDATE predictions SET record_json='{}' WHERE issue='2026323'")))
    check("T08_prediction_delete_blocked",lambda:expect(sqlite3.IntegrityError,lambda:l.conn.execute("DELETE FROM predictions WHERE issue='2026323'")))
    before=l.get_prediction("2026323")
    check("T09_source_conflict_fail_closed",lambda:expect(OfficialDataError,lambda:l.verify_prediction("2026323",sources(conflict=True))))
    after=l.get_prediction("2026323")
    check("T10_failed_verification_keeps_prediction",lambda: (_ for _ in ()).throw(AssertionError()) if before!=after else None)
    result,digest=l.verify_prediction("2026323",sources())
    check("T11_valid_official_source_fixture_verify",lambda: (_ for _ in ()).throw(AssertionError()) if result["hit_count"]!=11 else None)
    after_valid=l.get_prediction("2026323")
    check("T12_verification_does_not_modify_prediction",lambda: (_ for _ in ()).throw(AssertionError()) if before!=after_valid else None)
    check("T13_duplicate_verification_blocked",lambda:expect(DuplicateVerification,lambda:l.verify_prediction("2026323",sources())))
    stats=l.stats()
    check("T14_stats_exclude_test_fixture_from_formal_N",lambda: (_ for _ in ()).throw(AssertionError()) if stats["formal_prediction_periods"]!=0 or stats["formal_blindtest_N"]!=0 else None)
    l.close()
    l=FormalLedger(db,test_mode=True)
    check("T15_restart_prediction_persistence",lambda: (_ for _ in ()).throw(AssertionError()) if l.get_prediction("2026323") is None else None)
    check("T16_restart_verification_persistence",lambda: (_ for _ in ()).throw(AssertionError()) if l.conn.execute("SELECT COUNT(*) FROM verifications").fetchone()[0]!=1 else None)
    check("T17_failure_event_persistence",lambda: (_ for _ in ()).throw(AssertionError()) if l.conn.execute("SELECT COUNT(*) FROM failures").fetchone()[0]!=1 else None)
    check("T18_run_idempotency_first",lambda:l.register_run("run-001","STARTED",{"mode":"TEST"}))
    check("T19_duplicate_run_id_blocked",lambda:expect(sqlite3.IntegrityError,lambda:l.register_run("run-001","STARTED",{"mode":"TEST"})))
    l.close()

print("FORMAL_LEDGER_TESTS",len(passed),"PASS / 0 FAIL")
print("\n".join(passed))
