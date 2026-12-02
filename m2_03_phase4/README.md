# M2-03-PHASE4 — Isolated blind-test MVP

## Safety mode

This deliverable is simulation-only. It does not start formal prediction or blind testing. The only records created are fictional `SIMULATION` rows in a separate SQLite database under `m2_03_phase4/runs/`. Formal prediction records and formal blind-test N remain zero.

The P2 scoring core is extracted read-only from `inputs/R2-F11-REBUILT-V2.0-P2-2.zip` after checking the exact frozen SHA256:
`8e32c1bb2d9819caebf09fa07822c9820fd1f565c472a5e05f030d25f6044808`.

## Run

Open the Deepnote notebook **M2-03-PHASE4｜盲测系统MVP隔离闭环测试** and run all cells. The notebook imports `blindtest_system.py`, executes the isolated simulation suite, and saves:
- `SIMULATION_RUN_LOG.json`
- `PREDICTION_SAMPLE.json`
- `VERIFICATION_SAMPLE.json`
- `CUMULATIVE_STATISTICS.json`
- `SHA256SUMS.json`
- `m2_03_phase4/data/simulation_ledger.sqlite3` (persistent simulation ledger; each run also snapshots it as `simulation_ledger_snapshot.sqlite3`)

The SQLite ledger uses a unique primary key per issue, transaction locking, immutable-row triggers for predictions and verifications, and a separate failure-event table. Duplicate prediction and verification attempts are rejected. Failed validation does not modify the saved prediction, so a valid retry can proceed.

## Tests

The suite tests frozen P2 scoring on fictional historical draws; prediction save; duplicate prediction; simulated draw validation and hit calculation; duplicate verification; missing prediction/draw; duplicate numbers; out-of-range numbers; conflicting fictional source mirrors; failed verification and retry; immutability guards; cumulative statistics; and process restart/readback.

## Limitations / blockers

- The official CWL endpoint previously returned HTTP 403 from the Deepnote runtime. This phase intentionally makes no live official-data request. Real official draw acquisition remains BLOCKED.
- No Deepnote schedule has been configured or activated. Formal blind-test launch is not authorized.
- The SQLite database is persistent project storage, not WORM. A project editor with sufficient access can still delete/replace files. It is adequate for this isolated engineering test, not formal blind-test evidence storage.
- GitHub commit is a source-code backup, not an automatic deployment or runtime connection.
- The project notebook's simulation tests do not establish predictive advantage.

## Required before formal blind test

Resolve official data access, official source verification, per-issue sales cutoff, trusted pre-draw timestamp, durable immutable evidence storage, operational scheduling/notification, then complete M2-03 A—K acceptance and obtain separate user authorization. No such gate is bypassed by this MVP.
