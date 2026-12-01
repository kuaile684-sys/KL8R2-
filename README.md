# KL8 R2 Reconstruction Archive

This repository is dedicated to the R2 reconstruction line: source code, specifications, engineering reports, tests, verification evidence, and versioned delivery packages.

## Current delivery

- Original KL8 historical CSV: `data/raw/kl8.csv` (2,126 records; source blob SHA preserved; see `deliverables/M2-00A/CSV-ORIGINAL-DELIVERY.md`)
- V2.0 P2 CSV schema repair evidence: `deliverables/V2.0/P2/`
- Expected archive: `R2-F11-REBUILT-V2.0-P2.zip`
- Expected archive SHA256: `8e32c1bb2d9819caebf09fa07822c9820fd1f565c472a5e05f030d25f6044808`

The P2 evidence files are committed under `deliverables/V2.0/P2/`. The binary ZIP itself is not yet committed; the current GitHub connector write path accepts UTF-8 text for file creation and does not expose a direct binary upload operation. Do not treat the checksum sidecar as proof that the archive is present in this repository.

## Repository rules

- Keep each reconstruction version and repair stage in its own directory.
- Preserve original delivery archives and their SHA256 values; never overwrite a prior version.
- Keep source code, independent reference implementations, tests, logs, patches, and hash manifests together.
- Do not add real draw datasets or prediction outputs unless separately authorized.
- Engineering test success must not be described as evidence of predictive advantage.
