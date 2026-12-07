# Lab handover 2026-12-07u → next lab session

Supersedes `handover_20261207t_lab_next.md`. Binding in full: 07t's binding list (07s "Waiting on the operator" and
"Next" item 1; 07n "Open risks carried"; facts of 07s back to 07i; binding facts of 07h back to 06m as listed in 07s),
and 07t "Next" items 4-6 (Neon round on the report, then WP17 step 2 astra; prod pendings RC-535, RC-534 rename half,
RC-543, RC-545; the RC-410 A → DONE register item).

## Done this session (WP17 step 1, all in `audits/upstream_delta_v110_20261207/`)

- **Tooling (r3 list), commit `c53485ad1`.** `map_units.py` (DELTA_TIP in `main()`, `--abbrev=9`, datasetartifact/ →
  U5 + P-RFCHAT only via `PKG_ONLY`, writes `both.txt`, `merge_tree_conflicts.txt`, `register_paths.tsv`; exit 1 on
  residual or merge commits), `merge.py` (optional schema-checked overrides, an unknown key is not applied, exit 2 on
  UNSETTLED, exit 1 wins), `write_sets.py` (non-empty lines; T1 `28ea0b41b`, T2 `ae6482b4a`, T3a `b7e6827b4`, RC-408
  `a481822de` files; P-XLANG U1-U3 files already inside its globs), new `rescore_diff.py`, `conflict_map.py`.
  Controls: `DELTA_TIP=f4ffbe063` reproduces 12-01 sha/unit/packages; 12-01 `merge.py` replay byte-identical;
  rescore self-test 0 rows, injected flip found.
- **Two rename fixes found by D2 explorers** (`5a0bed23a`, `936f03fd6`): `git log`/`git show` and the `both.txt` tree
  diffs now use `--no-renames`. Effect: `both.txt` 258 (design said 253); the design's 2 "gone" conflicts are renames
  that still conflict (DESIGN.md correction added); 20 explored rows gained overlap (6 from empty). Batch TSVs keep the
  old overlap column; `merge.py` reads `commits_*.tsv`, which are current. Control still matches sha/unit/packages.
- **D1** (`abb82a04c`): residual 0 (after mapping 4 new upstream dirs by nearest 12-01 precedent: `internal/migration/`
  U4 + P-DEPLOY, `internal/service/ingestprogress/` U5, `internal/license/` U4, plugins/sdk/pyproject/test README OUT),
  merges 0, 117 conflicts. Batches of 61: 11 batches, 568 rows, 170 code rows.
- **D2**: 11 explorer outputs `out_*.jsonl`, 568 rows, all `read: true`, every batch sha exactly once.
- **D4** (`720db5d9d`): `conflict_map.tsv`, 117 rows, none without an upstream sha. Rerun it after D3 only if
  `map_units.py` changes again (it did not change unit/package rules since).
- **U6** (`720db5d9d` inputs; outputs `u6_register_a.jsonl` 39 rows, `u6_register_b.jsonl` 47 rows): row set =
  `u6_rows.tsv` (39 of 12-01 with 12-04 class, 46 open post-12-01 rows with a Go path from the explorer enumeration
  `u6_post1201_enumeration.tsv`, RC-555). d_candidate yes: RC-157, RC-497, RC-551, RC-555. Unknown: RC-122, RC-129,
  RC-397, RC-418, RC-458, RC-494, RC-499, RC-501, RC-503, RC-511. Explorer notes worth keeping: RC-325 — the tag's
  `addFileFromKB` has no folder lock, a merge taking the tag version drops the lab fix (`05796ce38`, `06b91d39e`);
  RC-68 — `CompleteSyncTask` untouched, defect survives; RC-100 replaced (now `datasetartifact/structure_graph.go`),
  defect persists; RC-140 defect_at_tag no.
- **R-del candidates** `rdel_candidates.tsv` (`5a0bed23a`): 62 rows by file filter + 5 12-01 overrides. Add the D2
  rows with kind `delete`/`move-to-ee` before adjudicating.

## Next (lab): D3 onward

1. **Mechanical overrides first** (generate in code into `lead_overrides.jsonl`; each copies the explorer row, changes
   one field, adds `"lead": "<reason>"`):
   - kind spelling: 38 `feat` → `feature`; 2 `perf` (ae1f1c30c U1, 8d074e5a5 U1) → `refactor` (lead call, state it).
   - `lab_conflict` from the definition: `textual` iff the **current** `commits_*.tsv` overlap is non-empty (re-run the
     validation; known: 682b80f7d U2, 0c5ff25a2 U4, 5f6d04c8d U5, and every row whose overlap changed in `936f03fd6`).
     Keep the explorer's semantic finding in `effect`.
   - `merge.py` applies one override per key (last wins silently): build the file so each key appears once, manual
     adjudications winning over mechanical ones.
2. **Unknowns: 71 D2 rows** (U5_INGEST_1 14, U4_DEPLOY_2 17, U3_CHAT_1 ~15, U4_DEPLOY_1 9, U3_CHAT_2 5, others few).
   Each is settled by the lead with evidence or stays UNSETTLED and is named in D5. Consider one bounded second-pass
   agent (not haiku) for the model-group failover family (5a6266f81, 31d14ecd4, b0398e802, 2ea8720a4, 1a008f30d,
   89422d064, 530fbd88c; lab dropped tenant model-group tables, migration.go:99-112) — brief from this list.
3. **Contradiction to settle:** `18b1637b0` (manual migration runner). U4_DEPLOY_1/_2 and U6-B: `InitDB()` loses its
   migrate arg, `checkDatabaseVersion`/`DevModeEnabled` removed, modes refuse to start until `--migrate`; replaces the
   lab `--migrate` path (cmd/ragflow_server.go:679, :811; lab `cmd/enrichment_verdicts.go` steps not in the runner).
   U5_INGEST_1 says its in-unit diff is a test helper only (both can be true). Read the diff; this is P-DEPLOY's main item.
4. **`replaces: yes` rows (≈50, list by `python3` over `out_*.jsonl`)**: verify each against code before D5;
   several are INFERRED by the explorer (18a0b0b4f, ef2e601d7). The 12-01 override `085dc5e88` (replaces no) now
   comes back yes from two explorers (lab tests pin redaction: handler/chunk_test.go:858 etc.) — R-del re-check.
5. R-del (D2b), then `merge.py` (expect exit 2 until unknowns settle), `write_sets.py`, `rescore_diff.py` against
   `upstream_delta_20261201/merged.tsv` (cause per row; rename-fix label changes are "tooling" noise — say so).
6. D5 `REPORT.md`, one Neon round, then WP17 step 2.

## Process notes

- Neon runs this session: 0. Advisor: 1 call (start).
- **RTK trap (new):** the shell hook summarizes `git log` output, so `git log … | wc -l` printed 50 instead of 716.
  Use `git rev-list --count` or `rtk proxy git …` for counts and evidence. Scripts calling git via `subprocess` are not
  affected. Worth a line in `feedback_shell_wait_traps.md` (not written yet; announce to prod when written).
- Explorer brief breaches (reported by the agents themselves): one rewrote its output via Bash Python, one used `sed`
  on its output, one wrote two temp files into the worktree and deleted them. Outputs validate; worktree clean.
  Several explorers had no Grep tool and used `git grep`; several did not run CodeGraph (U5_INGEST_1, U6-B).
- `AGENTS.md` is modified in the working tree and is not ours; every commit staged named paths only.
- Register sweep: no fork-side defect found this session (tooling and delta work only).
