# Register sweep 2026-12-14 (14s)

Three explorer tables (Haiku, read-only):
- `sweep_part1.tsv`: RC-433..RC-554, plus the 14 ids still open in the 12-04 recount;
- `sweep_part2.tsv`: RC-555..RC-714;
- `sweep_part3.tsv`: RC-715..RC-744, plus earlier ids whose entries sit late in the file.

A merge in code found no gaps in RC-433..RC-744.

The explorers' census_route and owner columns are inferred; treat every row as a pointer, not as proof. The lead
checked each A, B, UNSETTLED and open FIXED row against its entry, the ledger or git. These rows are wrong in the
tables:
- RC-223 is DONE (`register_recount_20261204/classes.tsv`), not UNSETTLED.
- RC-266 and RC-342 are DONE (the U12 paragraph), not B.
- RC-718 is DONE (X5a `343196d25f`).
- RC-720 is DONE, as the same defect as RC-731.

The result is in the register's triage paragraph "Register sweep 2026-12-14 (14s)".
