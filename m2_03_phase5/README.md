# R2-F11-M2-03-PHASE5

Status: **BLOCKED — formal blind-test launch not yet permitted**.

This directory contains Phase 5 launch preparation, source evidence, a derived history input, and a separate empty formal ledger. It does not contain any formal prediction record.

## Guard rails

- Frozen algorithm: R2-F11 V2.0-P2.
- Frozen archive SHA256: `8e32c1bb2d9819caebf09fa07822c9820fd1f565c472a5e05f030d25f6044808`.
- The Phase 4 source is read-only and matches the accepted GitHub branch version.
- The formal ledger is physically separate from the Phase 4 simulation ledger.
- Formal prediction writes require every P0 check to be PASS and an official, hash-bound P1 target-issue confirmation.
- The runner refuses inferred/unconfirmed target issues, drawn issues, hash mismatches, duplicate issues, and missing P0 evidence.
- No real target Top11 was calculated during this preparation.

## Files

- `source_probe.py`: live, read-only official-source probe; verifies P2 archive hash and ZIP integrity.
- `build_history.py`: verifies M2-01 historical data against official recent records and writes a separate derived history file.
- `formal_ledger.py`: append-only SQLite ledger schema and guarded write/verification operations.
- `formal_runner.py`: P0/P1-gated frozen-P2 prediction runner. Not invoked on a real target.
- `test_formal_ledger.py`: isolated tests using a temporary fixture database only.
- `data/official_history_through_2026322.csv`: derived history input; original files were not changed.
- `data/HISTORY_UPDATE_MANIFEST.json`: data lineage and hashes.
- `data/formal_ledger.sqlite3`: empty formal ledger schema; zero predictions, zero verifications.

## Current blocking item

A daily Deepnote read-only P0 source-check schedule is configured for 17:00 Asia/Shanghai (Schedule ID `34336`). Its first scheduled execution has not yet occurred. A manually triggered Notebook run does not satisfy P0-9. P1 has therefore not started, and no formal prediction has been created.

## Execution notebooks

- Source probe: `M2-03-PHASE5｜正式启动P0只读实测`
- Ledger tests: `M2-03-PHASE5｜正式账本隔离与故障安全测试`
- History update: `M2-03-PHASE5｜历史数据增量交叉核验`

## Automation status

Only the read-only P0 preflight schedule is configured. The formal prediction schedule and automatic post-draw verification cycle are **not deployed**. The single-period formal runner is guarded code only and has not been invoked on a real target.
