# R2-F11-REBUILT V2.0 — P2 CSV Schema Fix

## Scope

This change is limited to the CSV input contract. The accepted header is exactly, in this order:

`issue,date,numbers`

The reader rejects missing columns, additional named columns, duplicate column names, and additional unheaded row fields. It does not silently discard fields. Existing strict date validation, required-cell checks, and 20-number parsing/validation remain active.

## Implementation

`src/r2_f11/io.py` compares the complete `csv.DictReader.fieldnames` tuple to `REQUIRED_COLUMNS`. Exact tuple equality enforces both exact membership and order and rejects duplicate names. The existing `None in row` row guard rejects rows with more values than the exact header.

## Added tests

- `test_44_csv_exact_header_accepted`
- `test_45_csv_missing_header_column_rejected`
- `test_46_csv_extra_named_header_column_rejected`
- `test_47_csv_duplicate_header_name_rejected`
- `test_48_csv_extra_unheaded_field_rejected`

The original 43 tests remain present and unchanged. Total: 48 tests.

## Test result

The complete suite was executed with:

`python -m unittest discover -s tests -v`

Result: **48 tests run, 48 passed, 0 failures, 0 errors, 0 skipped**.

The ZIP was subsequently extracted into a clean directory and the complete suite was run again; the extracted-package result is provided as a separate delivery log.

## Protected components

The following files are byte-identical to the preceding V2.0 delivery:

- `src/r2_f11/core.py`
- `src/r2_f11/tickets.py`
- `src/r2_f11/cli.py`
- `tests/reference_impl.py`

Therefore this P2 patch does not change the frozen scoring formula, `S=20`, `PRIOR=0.25`, ranking/tie-break rules, Top11 logic, independent reference calculation, or ticket generation. No real draw data was used.

## Limits

This is an engineering input-contract repair only. It does not establish predictive advantage, historical source equivalence, or statistical significance.
