# Lab handover 2026-12-07v → next lab session

Supersedes `handover_20261207u_lab_next.md`. Binding in full: 07u's binding list (07t binding list; 07s "Waiting on the
operator" and "Next" item 1; 07n "Open risks carried"; facts of 07s back to 07i; binding facts of 07h back to 06m as
listed in 07s; 07t "Next" items 4-6: Neon round on the report, then WP17 step 2 astra; prod pendings RC-535, RC-534
rename half, RC-543, RC-545; the RC-410 A → DONE register item).

## Done this session (WP17 step 1, D3 part 1, all in `audits/upstream_delta_v110_20261207/`)

- **`merge.py` fix** (`68a0fac12`): the schema check ran on explorer rows before overrides and was never cleared, so a
  corrected `feat` row still exited 1. It now runs on the final row set; a key overridden twice is an error. Controls:
  12-01 replay byte-identical; one override clears exactly one error (39 → 38); a duplicate is reported.
- **Override pipeline:** `d3_overrides.py` builds `lead_overrides.jsonl` (113 rows) from mechanical patches (37
  `feat`, 2 `perf` → `refactor`, 7 → `textual` by overlap) plus `d3_manual.jsonl` (70 lead adjudications, each with
  evidence). Re-runnable; asserts key uniqueness and textual-iff-overlap.
- **Evidence tables:** `d3_evidence.tsv` (`d3_evidence.py`, per unknown row and unit file: line counts and Go
  functions both sides touch; hunk-header attribution is a pointer, not proof) and `d3_mergefile.tsv`
  (`d3_mergefile.py`, per-commit `git merge-file` conflicts per lab-modified file and function).
- **All 71 unknowns settled** (`39e813cce` + this commit). `merge.py` exits 0: required 738, rows 738, errors 0, all
  five packages **WAIT/ADOPT** (P-DEPLOY 30 yes, P-PARSERS 13, P-RFCHAT 20, P-SYNC 5, P-XLANG 5).
  - Rule R1-R3 for `replaces: yes` written in `DESIGN.md` ("D3 lead adjudication").
  - Manual `yes`: `530fbd88c` U3 (R3), `5e69d088d` U3 (R2: both store the think-bearing final in ChatCompletions;
    not R3, upstream changes `resolveReasoningLevel` by 1 line), `deb00e3c6` U3 (R2: lab deletes external data
    under a fork guard before the transaction, upstream defers to after commit), `5e5589ddb` U4 (R1: model_type bit
    collision), `f4d99ab4f` U5 (R3: deleteDataset split across a commit boundary).
- **Corrected premises:** the model-group table drop is upstream v1.0.0 code, not a lab drop (07u said "lab
  dropped"); the lab has no failover code of its own. `18b1637b0` is not a contradiction (U4 `yes` and U5 `no` score
  different unit files). 07u's `0c5ff25a2` note was right against the committed file; the explorer rewrite (below)
  changed it. (I first told the operator it predated the rename fix; that was wrong.)
- **Explorer rewrite incident:** the previous session's U4_DEPLOY_3 explorer was still running and rewrote
  `out_U4_DEPLOY_3.jsonl` after `936f03fd6` (8 rows). Adopted as its final output, with lead checks: `f9a53a377`
  (MinIO `Health` body identical base/HEAD) and `e5a51b680` (lab's only `build.sh` hunk is `run()`) `yes`→`no`
  verified; `80f3d4759` (lab `internal/observability` unchanged) verified; `64bc9f3f4` U4 overridden to `no`.
  **Before each `merge.py` run, assert `git diff --quiet HEAD -- out_*.jsonl`.**
- **Interim `rescore_diff.tsv`** (not final): 225 changes, 40 `replaces` flips; `cause` column empty.

## Next (lab): D3 part 2 onward

1. **Adjudicate the 40 `replaces` flips** in `rescore_diff.tsv` (the design blocks D5 on an unexplained flip). Five
   already have a verified cause, to be written into the cause column: `92e93c40d` U1 (unit scoring; U4 row carries
   yes), `deb00e3c6` U3 (R2, see above), `5e5589ddb` U4/U1 (the collision is scored on the U4 row owning
   `entity/types.go`; 12-01 had the override on U1), `e5a51b680` U4 and `64bc9f3f4` U5 (verified above). The other
   35 are explorer rows: verify each by rule R1-R3 with evidence; write corrections into `d3_manual.jsonl`, rerun
   `d3_overrides.py`, `merge.py`, `rescore_diff.py`. Decide how cause is recorded (extend `rescore_diff.py` to read a
   causes file, or fill the column in code).
2. **Verify every explorer `yes` row** (≈55; several INFERRED: `18a0b0b4f`, `ef2e601d7`), and the 20 rows whose
   overlap changed in `936f03fd6` (their `replaces: no` was judged without the overlap). `085dc5e88` U4/U5 now `yes`
   (lab pins redaction: handler/document.go:207-239, error_response_test.go, chunk_test.go:858) against the 12-01
   override `no`: R-del re-check.
3. R-del (D2b) on `rdel_candidates.tsv` plus D2 rows with kind `delete`/`move-to-ee`; 12-01 override rows.
4. `write_sets.py`, final `rescore_diff.py`, D4 rerun only if `map_units.py` changed (it did not).
5. D5 `REPORT.md`: name `0d202fac1`'s policy rewrite (U3 no-package code row, scored by no package); the startup
   family (`92e93c40d`, `18b1637b0` yes; `7c032b97e`, `f28d155eb`, `4df4e9bbf`, `13c5024ed` re-seat); the
   per-commit merge-file approximation. Then one Neon round, then WP17 step 2 (astra on the merge plan).

## Process notes

- Advisor: 2 calls (start; before handover, which found 8 evidence gaps, all fixed or recorded above). Neon: 0.
- RTK trap from 07u (summarized `git log` counts) still not written to `feedback_shell_wait_traps.md`; announce to
  prod when written.
- `AGENTS.md` modified in the working tree is not ours; commits stage named paths only.
- Register sweep: no fork-side defect found (audit work only).
