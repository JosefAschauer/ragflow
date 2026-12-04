# Register recount, 2026-12-04 (lab, housekeeping)

Closes sol F6 from `handover_20261204d_lab_next.md`: the register's tally (402 then) did not match its record count.
This is a recount, not a re-triage. No record changed class.

## Cause

The 2026-12-01 pass tallied 392 records (`register_triage_20261201/`). From `3d90f92ba` (2026-12-04) on, edits bumped
the tally for some records registered after the pass but not for others:
- In the tally: RC-408, RC-410, RC-414..421, by increments in `3d90f92ba`, `31522952b`, `bdbecdb01`, `6f43b81c7`,
  `82895c9f9`, `4f21cd6aa`, `b8b6c56b4`, `8006904f0` and `24dcc9b53`.
- Not in it: RC-378..407, RC-409, RC-411..413, RC-422..432.

The handover's "434" was the number of RC records (RC-1..432 with 232a/b) when F6 was written.

## Method

`recount.py` (run from the repository root) builds one state per record:
1. The 392 pass records take their state from `register_triage_20261201/table.md`.
2. Four documented moves of pass records are applied, each asserted against its old state: RC-103 A → D,
   RC-157 A → DONE, RC-139 B → DONE, RC-344 C → DONE (by way of B).
3. RC-378..432 take the class their own entry states. A provisional class counts under that class.
4. Checks:
   - The RC ids in the entries section must equal the table's ids (exit 1 otherwise).
   - The triage section's C and D lists are compared with the computed states. Only bullet-leading ids count in
     the C list. Annotation bullets (stale text, Go twins, upstream re-check) are not classes.

Output of the run at this commit: the C and D lists agree with every pass record. The only differences are records
registered after the pass, which the lists never covered.

```
records 447 = DONE 171 + A 2 + B 10 + C 166 + D 94 + UNSETTLED 2 + parent 2
```

The per-id result is `classes.tsv`. A future class change edits `POST` or `MOVES` in the script, re-runs it, and
copies the tally line into the register.
