# Register U7 diff review, sol r2 (2026-12-07, final round)

Scope: `git -C /home/jo/rf/ragflow_go diff -- docs/develop/production_bug_register.md` (192-line patch, blob `d4cc3f430`; AGENTS.md ignored). The questions: round-1 resolution, RC-537 at its cites, and new false sentences.
Reviewer: codex gpt-6.2-sol (profile: default; binary 0.174.0, `-s read-only`). The reviewer re-opened every cite below.
Tree check: the register diff after the Codex run is byte-identical to the captured patch (md5 `deae8a24...`). `git status --short` shows no new change. The prc267 worktree was read only at `1b6a53308`/`7291cb22c`, plus the uncommitted pin from disk.
Raw Codex output: `/tmp/claude-1000/s/563478152300/scratchpad/codex_r2.out`. The final report starts at its line 5087.

## Verdict: SHIP WITH FIXES

There is one Medium: the RC-537 trigger and reach ignore the one-time backfill marker. The rest are Low wording fixes. Every fix is text-only, and none changes a class.

## Impact checked

- `codegraph callers` (CLI, initialized):
  - `backfillForkDataset` ← `migrateForkSettingsBackfill` (`migration.go:1514`), plus tests.
  - `DatasetParserConfig` ← `backfillForkDataset` (`:1568`), plus tests.
  - `ProductionEnv` ← `planForkDatasetConfig` (`service/dataset/fork_routes.go:778`), plus tests.
  - `baseParserDefaults` ← `GetParserConfig` (`parser_config.go:130`).
- Codex ran CodeGraph `impact`/`callers`/`callees` on the same four symbols.
- Read directly:
  - the marker gate: `forkSettingsBackfilled` `migration.go:1270-1280`, version `gate-f-d` `:1265` (the same at `1b6a53308` and `7291cb22c`), early return `:1501-1506`;
  - the server-start refusal: `requireForkSettingsBackfill` `migration.go:1438-1445`, called from `database.go:399`;
  - `ForkProfileDAO.UpdateConfig` (`fork_profile.go:245-277`): it writes `parser_config` only and bumps no generation;
  - `SnapshotDocumentConfig`: the backfill creates missing `fork_document_config` rows only (`migration.go:1579-1588`);
  - the sidecar's `effective_vision_config` (`canonical_plan.py:316-335`): the dataset value of a dataset-owned vision key wins.
- RC-536 cites were re-read at `1b6a53308` and on the spike: `user_delete.go:145-178`, `:805-825`, `:944`, `:1076-1086`; spike `:154`, `:166`, `:455`, `:471`; `sidecar.go:295-299`; `fork_profile.go:68-95`.
- RC-534 cites:
  - prod `document_api_service.py:65-90` and `:120-148` at ragflow_p1 `85add0133`;
  - vendored `document_api.py:346-398` at `1b6a53308`;
  - Go `document_dataset_update.go:941-951`, `fork_document_update.go:165-197`.
- RC-514: prod `document_service.py:1868-1914`, `task_service.py:47-58` at `85add0133`.

## (2) RC-537 at its cites

Confirmed:

- `backfillForkDataset` is at `migration.go:1537`. The completion is `:1567-1569`, `UpdateConfig` → `DatasetParserConfig(method, stored, tenantLLMID, ProductionEnv())`. Both branches match.
- `baseParserDefaults` fills the pair from env (`parser_config.go:22-38`). `ProductionEnv` is `sentence_transformers` / `naver/splade-v3-distilbert` (`forksettings.go:81-88`). Both branches match.
- The vendored `vision_sparse_mode`/`vision_sparse_model_id` are at spike `vision_rag.py:259-268` and at `1b6a53308`/`7291cb22c` `:320-329`. An absent key reads as `off`/None.
- `_vision_schema_inputs` `"sparse"` is at `dataset_api_service.py:380`, both at prod `de13f98db` and at the prc267 commits. It is absent on the spike, which the entry states.
- There is no generation bump: `UpdateConfig` writes `parser_config` only. The pin is at `vision_test.go:134-166` (uncommitted). It asserts the four other inputs unchanged and the pair going `('off','')` → ProductionEnv on three configs.
- Class C, Low fits: the defect is real, conditional, and not reached today.

Faults: F-1 (trigger and reach), F-2 (effect overstated), F-3 (census and pin cites).

## Findings

### F-1 Medium (new text) — RC-537 trigger and reach ignore the one-time marker. VERIFIED (Codex RC-537a, reviewer)

- **Claim.** "Trigger: any row without the sparse keys before a `--migrate` (U12's included), or a change to the backfill." Reach: "a row without the keys needs an external write."
- **Evidence.**
  - `migrateForkSettingsBackfill` returns before listing profiles once `system_settings` `fork_settings.backfill` holds `gate-f-d` (`migration.go:1501-1506`; version `:1265`, unchanged at `1b6a53308` and `7291cb22c`).
  - Every server mode refuses to start without that marker (`requireForkSettingsBackfill` `:1438-1445`, `database.go:399`). So any lab database a server has run on already carries it.
  - U12's `--migrate`, or any later one, therefore never reaches `backfillForkDataset`, whatever the rows hold. Reaching the backfill needs a database without the marker, or a change of `forkSettingsBackfillVersion`. The key census is secondary.
- **Fix (paste-ready).** Replace the Reach and Lab bullets with:
  > - Reach: none today. The backfill runs once per database: `migrateForkSettingsBackfill` returns early once `system_settings` `fork_settings.backfill` holds `gate-f-d` (`migration.go:1501-1506`), and server modes refuse to start without it (`requireForkSettingsBackfill`, `:1438-1445`), so every lab database a server has run on is past it. A read-only count on lab MySQL (2026-12-07) also found both keys in `parser_config` on all 27 `fork_dataset_profile` rows.
  > - Lab: **C, Low.** Trigger: a `--migrate` over a database without the marker whose profiles lack the sparse keys (an import or restore), or a change of `forkSettingsBackfillVersion` or of the backfill. Fix shape: unchanged.

### F-2 Low (new text) — RC-537 effect sentence overstates. VERIFIED (Codex RC-537b, reviewer); the refusal detail is SUSPECTED

- **Claim.** "On a row without the keys, the backfill therefore turns sparse retrieval and sparse indexing on."
- **Evidence.**
  - The pair only matters when vision is on. The pin's `empty` case is a vision-off config and changes nothing effective.
  - On indexing, the dataset value of a dataset-owned vision key wins, and a document's explicit `enable_vision_rag: false` opt-out still wins (`vision_sidecar/canonical_plan.py:316-335`).
  - Codex adds that a run whose collection already exists with a different recorded `vision_settings` can be refused at the gateway (`forkrun/sidecar.go:548-559`) rather than write silently. This reviewer did not trace that path end to end.
- **Fix.** "On a vision-enabled dataset without the keys, the backfill therefore switches the dataset's effective sparse mode and model from `off`/none to the production defaults (a document's explicit vision opt-out excepted): no vision generation bump, ... ." Keep the rest of the sentence.

### F-3 Low (new text) — RC-537 census and pin cites. VERIFIED

- **Claim.**
  - "found both keys on all 27 `fork_dataset_profile` rows".
  - "Evidence: the U7 pin `TestBackfillDefaultsKeepTheVisionSchemaInputs` (`internal/forksettings/vision_test.go`, `prc267/go`)".
- **Evidence.**
  - The pair lives as JSON keys in `fork_dataset_profile.parser_config` (`UpdateConfig`, `fork_profile.go:245-277`). It is not in columns, and `vision_settings` is a separate JSON.
  - The pin is uncommitted in the prc267 worktree, so the cite resolves at no commit today.
  - No run of the pin was observed in this review.
- **Fix.** Name `parser_config` in the census (F-1's text does). Cite the pin as "uncommitted in the U7 work on `prc267/go`", and replace that with its commit when it lands. Write "confirmed by a pin" only once the pin has run green on the branch.

### F-4 Low (C-1 fix text) — RC-534 third failure point conflates the File and index failures. VERIFIED (Codex, reviewer)

- **Claim.** "The rename fails after the document name is written (in the linked File or the index update ...). ... so the File row keeps the old name on both sides."
- **Evidence.**
  - Prod writes the document name (`document_api_service.py:65`), then the File (`:68-72`), then the index (`:84-90`).
  - Go writes the document name (`document_dataset_update.go:942`), then the File (`:946-950`), then the index branch after `:953`. All of these go through `dao.DB`, outside any PATCH transaction.
  - On an index-update failure the File row already holds the new name, and the chunks keep the old title.
  - The retry comparison is prod `document_api.py:398`; `:397` is the comment.
- **Fix.** "**The rename fails after the document name is written.** A retry sees the name already equal (prod `document_api.py:398`; Go `fork_document_update.go:174`) and skips the rename. A failed File update leaves the File row at the old name; a failed index update leaves the chunks' title fields at the old name. This does not converge; ...".

### F-5 Low (C-2 fix text) — RC-534 prod reset description overstates. VERIFIED (Codex, reviewer)

- **Claim.**
  - "`_write_reset_fields` ... writes `parser_id`, `pipeline_id` and `parser_config` in one locked transaction".
  - "With the same method and a config-driven reset, the first (pipeline) reset runs with `carry_config=False`".
- **Evidence.**
  - Same-method `update_chunk_method` resets only when the document has a `pipeline_id` (ragflow_p1 `85add0133` `document_api_service.py:128-139`). Otherwise the only reset is the carrying one (vendored `document_api.py:380-384`).
  - `_write_reset_fields` writes only the fields its caller supplies (round-1 C-2 evidence, `:198-213`).
- **Fix.** "The last reset carries the config write: `_write_reset_fields` (`:195-214`) writes the fields it is given (method, pipeline, config) in one locked transaction, after the cleanups. With the same method and a config-driven reset, a document with a pipeline gets a first (pipeline) reset with `carry_config=False` (`:376-384`)."

### F-6 Low (C-4 fix text) — RC-536 "created or started after `:944`". VERIFIED (Codex, reviewer)

- **Evidence.**
  - `:944` plucks the user's ingestion task ids.
  - `lockDeletedTasks` (`:1082`) re-reads exactly those ids `FOR UPDATE` and refuses RUNNING/STOPPING (`:813-820`).
  - A listed task that starts after `:944` is seen by that locked read, and once locked it cannot start before the commit. Only a task absent from the `:944` scan escapes.
- **Fix.** "the late task is created after `:944` (absent from its id scan), its run records its settings ...".

### F-7 Low (C-6/R-4 fix text) — RC-514 exception is still too narrow. VERIFIED (Codex, reviewer)

- **Claim.** "It purges once re-enabled unless an enrichment row stands beside complete ingestion rows".
- **Evidence.**
  - `additive_row_exists` counts any non-ingestion row, not only enrichment: RAPTOR, GraphRAG and the rest of `_NON_INGESTION_TASK_TYPES` (`task_service.py:47-58`; `document_service.py:1908-1910`).
  - The purge branch also needs `has_ingestion_task` (`:1914`), so a CANCEL with only additive rows never purges.
- **Fix.** "It purges once re-enabled only when it has an ingestion task and the parse does not stand (`document_service.py:1907-1914`): a non-ingestion row beside complete ingestion rows (`parse_stands`), or no ingestion row at all, leaves it unpurged (RC-491; twin review F14)."

## (1) Round-1 disposition

| R1 ID | R2 result |
|---|---|
| C-1 | Resolved in substance (three failure points, shared gap recorded); wording fault F-4 |
| C-2 | Applied; the surrounding sentence still overstates (F-5) |
| C-3, R-5 | Resolved (sweep `--apply`, legacy points outside it; collection drop vs document points) |
| C-4 | Resolved except "or started" (F-6) |
| C-5 | Resolved |
| C-6 / R-4 | Partly resolved (F-7) |
| C-7 | Resolved |
| R-1 / C-8 | Resolved: the RC-417 A → DONE move sits only in the untallied 2026-12-07 note. The tallied-moves paragraph is unchanged. A 2 stays consistent with "does not count these". |
| R-2 | Resolved: RC-535 Lab D with reach evidence, residual RC-536 (C); the triage note matches |
| R-3 | Resolved: spike window sentence matches `user_delete.go:154`, `:166`, `:455`, `:471` |
| R-6, R-7, R-8, R-9 | Resolved (`:149-153` leases; `sidecar.go:295-299` and `fork_profile.go:85-95`; header cites `u6_sol_r1_findings.md` U6-01, a file on `prc267/go` only; RC-286 twin) |

## (3) New false sentences

F-4 to F-7 come from the round-1 fix text, and F-1 to F-3 from the new RC-537. No other edit was found false on the spike. prc267-only claims carry the branch name.

## Tests touched

None. This is a docs-only diff, and no tests or live queries were run. The B22 pin was read from disk but not executed.

## Remaining risk (final round)

- F-1 to F-7: the documentation errors are **regressions of this batch**, introduced by the round-1 fixes or the new entry. Each is closed by its paste-ready text above.
- RC-537 runtime: a pending backfill (an unmarked database or a version bump) silently enables sparse on vision datasets without the keys. **Pre-existing** (code), not reached today.
- RC-534 post-write rename non-convergence (File or index): **pre-existing** on both sides.
- RC-536 late-document collection orphan (both lab branches): **pre-existing**; U6 narrows it on `prc267/go`.
- RC-535 prod vision leftovers on user delete: **pre-existing** (prod).
- Unverified: the gateway refusal path in F-2 (SUSPECTED); the B22 pin is not yet run or committed.

## Lead disposition (2026-12-07)

F-1 to F-7 were applied with the paste-ready text. F-2 keeps Codex's gateway refusal as SUSPECTED in the entry. F-3: RC-537's evidence cites the pin as uncommitted, the header says "measured by a test run", and the cite is replaced when U7 commit 2 lands. The review is closed at two rounds; the remaining risk is as listed above (pre-existing items only).
