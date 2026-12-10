# U14-R facts gathered (2026-12-09, lab session after handover 09w; NOT yet written to register/PLAN/ledger)

All code reads at wp17 `/home/jo/rf/ragflow_go-wp17` @ `0e2a67c02`; BASE = `72032afa8` (merge first parent).
Class rule applied (advisor + feedback_fix_all_branch_bugs): record "defect at merged tree" as fact; class moves only
where the merge changed reach or fired a trigger. None of the rows below becomes B. The review then found RC-619 (merge-introduced,
A-candidate; register), which gates U13a through the new unit U14-F.

## RC-617 (L30 gap) — class C
- `readVersion` reads table `database_version` (`internal/migration/runner.go:131-145`); unversioned → baseline
  AutoMigrate (`:107-117`). Pre-merge code has no `database_version` (git grep at 72032afa8: none).
- Lab MySQL probe 2026-12-09 21:58 (golab, read-only): no `database_version` table; `knowledgebase` has
  `structure_published` and `vision_generation`. So (a) no → **C**. U13's first `--migrate` runs the baseline.
- Trigger: any fork column added after U13 versions the DB must go through `MigrateForkSteps`/`ForkStepsReady`
  (`internal/dao/fork_steps.go`, `internal/migration/README.md`). Re-probe at the U13 preflight.

## RC-618 — C, test-only, pre-existing (sol #9): text in review_u14d_sol_r1_dispositions.md #9.

## RC-614 — reach paragraph already in the register (both reach changes). Only add L96's cite for the
non-DeepDOC early return: `internal/parser/parser/pdf_parser_common.go:477-497` (L96 at tip, prompt :4696-4703).

## RC-494 narrowed (tip)
- `MaxDeliver: 16` now `internal/engine/nats/nats.go:354`; SCHEDULED/RUNNING exhaustion unchanged: yes.
- STOPPING: startup pass `internal/ingestion/service/ingestion_service.go:333`, `recoverStoppingTasks` `:1773-1788`,
  per task `finalizeStoppingTask` `:1797-1811` under `leaseForkRun` (DZ applied); fork-profile STOPPING also by
  `sweepForkStoppingTasks` (`fork_document.go:389-417`, every `forkSweepInterval` 30 s `:322-324`, `:374`/`:384`);
  redelivery `service/ingestion_task_service.go:424` → `FinalizeStoppingTask` `:1753`.
- Narrowed: fork-profile STOPPING closes within one sweep after the lease lapses; upstream-profile only at restart
  or redelivery. Class C stays.

## Seven U6 rows (defect at merged tree)
- **RC-129: yes, narrowed.** Go `TextMerge` (`layout/layout.go:421`, unchanged by merge and by upstream
  db1cd5929..v1.1.0) restores an encoded text-layer space (`restoresTextLayerSpace` `:488`, RC-329) and the vendored
  `_text_merge` uses `_boundary_space` (`pdf_parser.py:1189`, `:1203`). OCR-recognised boxes (no text layer) still
  plain concatenation. Tag's join rule: plain `cur.Text += nxt.Text` (v1.1.0 layout.go:447). C unchanged.
- **RC-397: yes.** `PythonStr` json.Number beyond int64 → float (`common/python_str.go:40-46`); dedupe
  `dedupePythonStr` `metadata_utils.go:660-672` (called `:634`). Merge changed metadata_utils only in
  ParseAndConvert. C unchanged.
- **RC-418: yes.** PLAN:372 "mechanism not located" is stale (located 12-04). Upstream folded
  `charsOutsideDetectBoxes` into `matchCharsToBoxes` (`parser_ocr.go:449`, threshold `1e-6` `:461`, uncovered filter
  `:489-493` with `usableNativeChar` `:363`, `X0 >= X1` `:368`): zero-width marks still in neither path. C unchanged.
- **RC-458: yes (Go residual narrowed).** Tag v1.1.0 has no Python store layer (`git ls-tree v1.1.0`: no
  rag/utils). Vendored `qdrant_conn.py`/`doc_metadata_service.py` unchanged by merge. Go: `recreateSkillIndex`
  (`skill_indexer.go:923-937`, from ReindexAll `:481`) still drops the probe error (`exists, _ :=` `:925`) but a failed
  drop now fails (`:928-932`, was warn). `deleteSkillByName` callers still only Debug (`:200-201`, `:309-310`).
  Infinity-gated `:188`. C unchanged.
- **RC-499: no (prod form).** CE has no page-history delete: `file_commit.go` unchanged in merge;
  `DeleteMergedWikiPages` (`knowledge_compile/writer.go:168-188`, callers `consumer.go:1180`, `:1462`) records
  removals only through the edition recorder, nil in CE (`knowledge_compile/stub.go:25-31`). History always kept;
  the parity question keeps C.
- **RC-501: yes.** Infinity `Search` (`infinity/chunk.go:925`) still skips every non-transport `GetTable` error
  (`:1167-1180`); error only if no table answered (`:1518-1519`). New upstream `SearchByRegexp` does it right
  (`:1652-1665`). Infinity not lab store; C unchanged.
- **RC-503: yes, C holds.** Tag has no Python store. Vendored unchanged. Go `ChunkStore.list` unchanged in shape
  (`qdrant/chunkstore_search.go:334-367`, scrollUpTo `need=offset+limit`). New in merge: upstream `a18c60ba1`
  `engine.VisitChunkGroups` (`internal/engine/group.go:23-88`) pages by offset (1000) on engines without
  `GroupChunks`; Qdrant has none (only ES/Infinity). Callers: `knowledge_compile/reader.go:249`,
  `document/knowledge_compile_status.go:66`, `datasetartifact/service.go:1005,1139,1451,1807`,
  `datasetartifact/structure_graph.go:104` (they replace pre-merge offset loops in the same consumers). Visitors read
  at the call site collect only, with no engine write inside (first ~30 lines each; lead skim, not a full read).

## RC-68
The explorer agent's connector table is `inputs/u14/rc68_connectors.md`. The lead re-read webdav `:212-215`, slack
`:485-489` and the runner's return-before-`CompleteSync` path. The summary is in the register under RC-68.

## PLAN §8 F1 (W12)
PLAN.md:724-725 already matches the code: profiles through the caller's db, `EnginePurger{DB: dao.DB}`
(`user_delete.go:611-617`, `:654`). Add only the nil-engine branches: preStage skips the qdrant memory refusal and the
external drops on a nil engine (`:214`, `:233`); `guardForkDocuments` refuses a nil engine or store when fork
targets exist (`:651-652`). PLAN rows 342/345 already carry decision B (worklist item 16 done).

## Written (2026-12-10)
The register edits, the PLAN U14 DONE line and F1 branches, and the ledger checkpoint are written; the review is
`review_u14r_sol_r1.md`. Next: U14-V.
