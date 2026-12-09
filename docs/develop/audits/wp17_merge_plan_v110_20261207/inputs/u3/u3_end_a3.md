# U3 end, unit A3: `dropped_lines` rerun, every row explained (2026-12-09, lead)

Plan: `u3_end_plan.md` rev 3, row A3 (gate row 9).

## Steps and outputs
1. **Record copy fixed** (`../dropped_lines.py`): the lab parent is named explicitly (`LAB = 72032afa8`, not the repo's
   `HEAD`), the conflict state comes from `../hunks.tsv` (117 paths) instead of the empty live `--diff-filter=U` set,
   both sides split on `"\n"` only, and a `.full.tsv` lists every dropped line.
2. **Run on tree `90b2358544c7`** (index == worktree; A1 and A2 staged): `dropped_final.tsv` (201 files: 116 clean, 62
   conflict, 23 FILE-GONE) and `dropped_final.tsv.full.tsv` (3,897 line rows). Layer 6's 171-row run had compared
   against the main checkout's `HEAD`, so its counts differ.
3. **Mechanical join** (`dropped_join.py`, about 5 s): MOVED 256 (net gain elsewhere against both parents covers the
   drop), RECORDED 37, TAG-FILE 49 (6 files equal to the tag's blob), FILE-GONE 2,564 (23 files), RESIDUAL 991
   (162 files) → `dropped_final_classes.tsv`.
4. **Verdicts at the code** for the non-mechanical rows: four read-only explorers, id-keyed groups in `a3/`
   (`g1_cmd_dao`, `g2_go_prod`, `g3_go_test`, `g4_web_gone_tagfile`, each `.tsv` + `.verdicts.tsv`; brief
   `a3/brief_common.md`). G4's verdicts were produced by its rule table and join (`a3/g4_rules.tsv`, `a3/g4_join.awk`;
   0 rows without a rule), with one regex widened by the lead (`non-stream` → the C23 think rule, as G4 flagged).
5. **Final table** (`a3/finalize.py` → `dropped_final_explained.tsv`): 3,897 rows, 201 files, **0 unexplained, 0
   NEEDS-FIX, 0 UNSURE**.

| join class | RULED | RENAMED-OR-REWORDED | UPSTREAM-SUPERSEDED | mechanical |
|---|---|---|---|---|
| RESIDUAL | 751 | 176 | 64 | — |
| FILE-GONE | 2,527 | 24 | 13 | — |
| TAG-FILE | 23 | 4 | 22 | — |
| MOVED / RECORDED | — | — | — | 256 / 37 |

## Lead verification
- **Citations:** every merged-tree `path:line` in the explorers' evidence resolves (1,931 checked, 0 out of range).
- **Sample read at the code:** `laws.tsx` `ownerTenantId` → the tag's `useResourceTenantId` (`knowledge-base-context.tsx:37`
  at the tag); the migrate-lock "still held" test → `migration/lock_mysql_integration_test.go:74-90` (G1-b); the
  `serenedb` `UpdateMetadata` comment (G2 caveat 3) is the tag's "replaces" text already (`serenedb/metadata.go:112-114`),
  so G2's "stale comment" note is wrong.
- **Lead override, G1's 9 NEEDS-FIX** (`a3/lead_overrides.tsv`; ids 188, 189, 194, 195, 201-204, 221): `--admin-host`,
  `--ingestor-concurrent-workers`, `--ingestor-page-concurrency`, `--name` and `-p` are upstream v1.0.0 flags
  (`db1cd5929:cmd/ragflow_server.go:132-139`), which upstream v1.1.0's kingpin parser removed. The ruling takes the
  tag's kingpin (`res_G1.md:340`), and layer 6's flag sweep found no runtime user (`report_layer6.md:84-85`). Verdict
  UPSTREAM-SUPERSEDED. The stale `--deepdoc-inference-*` comments in `conf/service_conf.yaml` are the tag's own text (the
  file equals the tag's). For C1: the removed flags are a recorded behaviour change (layer 6 "For U14").
- **G3's lost pins outside the rows** (test functions present at LAB, absent from the merged tree):
  - `TestResolveSavedProviderModelConfigUsePermissionCannotOverrideSavedEndpoint`: upstream's test (`91a53bc2d`),
    renamed and narrowed by upstream's D8 commit `60d466f44`. The behaviour stays: a non-owner with override fields
    is denied (`model_service.go:373-374`). UPSTREAM-SUPERSEDED; pin-coverage gap recorded for C1.
  - `TestNLPRetrievalAdapter_ResolveEmbeddingModelPriority`, `TestParseRejectsInaccessibleDataset`,
    `TestUploadDocumentsHandler_LocalPartialFailureOmitsData`: all present at the base (upstream v1.0.0) and removed
    by upstream commits in the tag's ancestry (`a97301275`, `d913e2dab` under D8, `d4bff6deb`/`a26066c87`).
    UPSTREAM-SUPERSEDED (the merge took upstream's changed behaviour as ruled: D8, D6).
  - **`TestUpdateChunkMarksWikiDirtyWhenImageRemovalFails`: a pin gap on lab-kept behaviour.** Present at the base
    and LAB, removed at the tag. The merged `UpdateChunk` keeps the lab ordering (wiki marked dirty before the image
    removal, under DC; `chunk/chunk.go:1735-1754`), and the merged `chunk_test.go:1816` still cites the removed test.
    **Done in Phase A:** lab-only `internal/service/chunk/chunk_wiki_dirty_lab_test.go` (staged), defining
    `TestUpdateChunkMarksWikiDirtyWhenImageRemovalFails` (cells: remove fails, replace fails, remove succeeds as the
    control). Lead re-read: anchored `--- PASS`, package run 0 FAIL (`u3-work/end/a3pin/narrow.log`, `package.log`);
    mutant m1 (the mark moved after the removal) and m2 (the call removed, `_ = editVersion` to compile) killed with
    `markWikiDirty calls = [], want [[chunk-1]]` (`mut_m1.log`, `mut_m2.log`). Not pinned (recorded gap for C1): an
    Available-only change, append mode, and the no-trigger cell with a failing removal. Tree after it: `8d12085b8`.
    A3 re-run on that tree: `.full.tsv` byte-identical; no web change, so A5 carries.
  - `TestBatchUpdateDocumentStatusRetainsPartialFailure`: ruled "record the removal" (PLAN §8, gate row 11), C1.
- Not lead-read: the remaining explorer verdicts row by row. Their file-level evidence was checked by citation
  validity and the sample above; G3 and G4 assigned many rows at file or test-function level (their caveats).

## Freeze 2 addendum (2026-12-09, lead)
- **Trigger:** Phase B round 1 on T1 `8d12085b8`, B2: `TestEnrichmentRulesDigest` red. Its inputs include
  `internal/ingestion/forkindex/enrichment.go`, whose header comment layer 5 r3e reworded (Python path dropped,
  `report_layer5_r3e.md:29`). That layer's gate ran `forkrun` with a filter (`no tests to run`), so the pin never saw it.
- **Fix (Phase A):** digest re-recorded at version 5, no raise (comment-only input change), reason in the const's
  comment. Red before (`u3-work/end/fix2/digest_pin_before.log`), PASS after with the `rules:5` assertion
  (`fix2/digest_pin.log`). Tree T2 `01ed56d39`, `refs/wp17/u3-end-code-2` = `dc649dae5` (`u3-work/end/b0_2.txt`).
- **A3 on T2:** `dropped_lines.py` gives one new row, the old digest const (3,898 rows, 202 files).
  Join records (reconstructed, not named before): `u1/u1_sweep.md`, `res_G1.md`, `res_G2a.md`, `res_G2b.md`,
  `res_G3.md`, `res_G4.md`, `u3/report_layer5_r3_7.md`, `u3/report_layer6.md` (`fix2/a3/join_cmd.txt`). Check: the join on the old
  `.full.tsv` reproduces the old classes except one row (id 3587, `chunk_image_restore_test.go`, RESIDUAL → MOVED by
  the A3 pin file's net gain; a worktree drift since the A3 join on `90b2358`, not a record difference).
  Verdict ids carried by key (file, merge state, line, occurrence) with `a3/remap_ids.py` (0 old keys lost); the new row
  is lead override id 3198 (RULED). `finalize.py`: 3,898 rows, 202 files, **0 unexplained, 0 NEEDS-FIX**.
  No web change, so A5 carries. Work files: `u3-work/end/fix2/a3/`.

## Freeze 3 addendum (2026-12-09, lead)
- **Trigger:** the U3 fix batch (F1-F7, D, RC-602), tree T4 `4578af07d` (`refs/wp17/u3-end-code-3` = `11afe29b2`,
  `u3-work/end/b0_3.txt`). Work files: `u3-work/end/fix3/a3/`.
- **`dropped_lines.py` on T4:** 3,959 rows, 204 files (T2: 3,898, 202). Against T2: 63 new rows, 2 gone.
- **New rows, checked in code** (`a3/newrows_check.tsv`): each of the 63 is in a file of
  `git diff 3e38ece76 4578af07d`, its line count at T3 is at least the lab count, and its count at T4 is below it
  (63/63). They are lab lines the fix batch rewrote: F5 (`file_object.go`, `file_folder.go`), F2/F3
  (`ingestion_service.go`, `ingestion_task_service.go`, both gate test files), F6 (`sync_document.go`, its test) and
  the RC-602 hunk (`fork_done_gate_test.go`). The lead read the five production files' hunks. 3 rows join as MOVED,
  and 60 RESIDUAL rows get a lead override (RULED, unit cited; generated by `a3/overrides3.py`).
- **Gone rows:** the two `chunk_image_restore_test.go` "insert refused" lines (old verdicts RULED, ids 3535 and 3577).
  F7 S1-F6 restored them. `a3/remap_ids.py` now leaves a vanished key out, lists it in `a3/vanished.tsv` and fails
  unless `--vanished-ok` is given.
- **Join control:** the join on T2's `.full.tsv` against the T4 worktree changes one class: id 3543
  (`chunk_image_restore_test.go`, `if ok {`) goes RESIDUAL → MOVED via `cmd/fork_mode_wiring_test.go` +1 (F7 P6). The
  other differences are gaining-file lists of MOVED rows and the file order of RECORDED rows, with the same class.
- **`finalize.py`:** 3,959 rows, 204 files, **0 unexplained, 0 NEEDS-FIX** (MOVED 261, RECORDED 37, RESIDUAL RULED
  808).

## Freeze 4 addendum (2026-12-09, lead)
- **Trigger:** the sol round-2 findings 1-6, fixed on the operator's decision. Three pins were tightened (test files
  only) and three doc lines changed. Tree T5 `848a38697` (`refs/wp17/u3-end-code-4` = `abf2cff1a`,
  `u3-work/end/b0_4.txt`). Work files: `u3-work/end/fix4/a3/`.
- **`dropped_lines.py` on T5:** `dropped_final.tsv` and `.full.tsv` are byte-identical to T4's. The join on T5 gives
  0 class changes against T4's classes table (3,959 rows). T4's verdict tables and `finalize.py` result therefore
  hold unchanged: **0 unexplained, 0 NEEDS-FIX**. No web change, so A5 carries (B6 re-runs it).
