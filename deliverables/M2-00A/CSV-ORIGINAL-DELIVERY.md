# M2-00A — Original KL8 CSV delivery

## Delivered source file

- Repository path: `data/raw/kl8.csv`
- Original source: [cs4745/PickWise/data/kl8.csv](https://github.com/cs4745/PickWise/blob/main/data/kl8.csv)
- Source Git blob SHA: `909b45a6a9b248507eaf5213252a7d3b738e5b30`
- SHA-256 (UTF-8, original BOM preserved): `43eede9536ee65f48006dc1c41345d995acf468ecc3c42fd520b72d04307ae74`
- Original file size: `204128` bytes
- Data records: `2126`
- Issue range: `2020001` through `2026305` (file order is newest first)
- Original header, preserved without schema conversion: `issue,date,front,back,source`

## Delivery verification

The file was fetched back from this repository after commit. Its Git blob SHA is identical to the source blob SHA:
`909b45a6a9b248507eaf5213252a7d3b738e5b30`.

The UTF-8 BOM and original CSV header are preserved. The dataset has not been converted to the frozen P2 schema. A future P2-compatible derivative must be written as a separate, versioned artifact, retaining this original file unchanged.

## Known provenance caveat

The source repository's `data/validation.json` previously reported a different SHA-256 for this CSV:
`eeee71a4c1b7a64bb0151926df8edc1cddefbe3c95f16f7140fda04647c50de7`.
The reason for that discrepancy is unknown and is not represented as resolved by this delivery.

## Scope boundary

This commit delivers the original historical CSV only. It does not run R2-F11 scoring, generate historical scores or Top11 selections, perform backtests, tune parameters, or claim predictive advantage. Formal historical scoring remains subject to separate explicit authorization.
