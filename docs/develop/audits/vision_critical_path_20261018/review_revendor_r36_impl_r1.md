# Review: r36 re-vendor implementation, round 1

Reviewer: codex gpt-6-astra (profile: default), with every finding checked against the code by the
Claude reviewer agent (in-model verification ran alongside).
Scope: `git diff 002430983..HEAD` on `revendor/r36` (11 commits, 769826212), worktree
`/home/jo/rf/ragflow_go-revendor-r36`. Fork reference: `22bb64331` (read-only).

## Impact checked

CodeGraph was initialized in the worktree (`.codegraph/`). Codex ran CodeGraph impact, callers and callees across the
merge, the wrapper, the Go guards and settings, and both web PUT callers. The verifier used the `codegraph` CLI:
- `updateChatREST`: callers `ChatService.UpdateChat` (PUT, chat.go:874) and `PatchChat` (chat.go:879).
  `ChatService.UpdateChat` (all 16 references, `codegraph callers UpdateChat --file internal/service/chat.go`): one
  non-test caller, `updateChatByMethod` (handler/chat.go:478, route `PUT /:chat_id`). The rest are tests
  (`putOver`, `putSetting` helpers). No CLI or agent path sends `llm_setting` to it.
- `normalizeVisionModelPairs`: callers `Create` (chat.go:268, `submitted` nil = every pair) and `updateChatREST`
  (chat.go:989).
- Web PUT callers (grep `updateChat(`, a literal): `chat-settings.tsx:176` and
  `chat-box/next-multiple-chat-box.tsx:176`. **The second one is not adapted** (finding 1).
- `checkFilterIndex`: callers `checkVisionPayloadIndex` and `checkPayloadIndex` (forkindex/gateway.go). No other Go
  list of index schemas (`labdata/qdrant.go:204` only forwards field/schema).
- `textSearchLeaf` / `documentScrollLeaf` (grep, package vars): shapes.go:676/679 (hybrid prefetches), :703 (S14),
  :857 (S16). The flag is on no other leaf. Fork side: `_exclude_structure_graph_rows` has exactly one caller,
  `Dealer.retrieval` (search.py:2728); the S16 retry reuses `req["must_not"]` (search.py:1526). The other
  `retriever.search` callers (chunk_api, dataset_api_service, graphrag, visual_graph, search.py:747 VG relations) are
  Go-owned routes or other shapes.
- `dropEnrichmentTriggerOnReset`: one caller, `PlanDocumentPatch`. `StepReset` producers: document.go:519, 533, 538,
  566, 569. Checked against the fork's `reparse_needed` (document_api.py:346-350) and its reset branches (:386-403):
  pipeline_id present (including null), a method change, the same method on a pipeline document, a template-group or
  OCR-override change with or without the same chunk_method. All map 1:1.
- `bounded_adjudicator`: installed once (canonical_enrich.py:663) over `artifact_enrichment._adjudicate_candidate`.
  Fork callers: `adjudicate_abstain_candidates` (one per document, task_handler.py:809; passes `_take_call`) and
  `adjudicate_decisions_for_eval` (passes no `take_call`).
- `make_gateway_lease` accepts `**kwargs`, so the fork's new `lock_value=` (RC-44) is admitted; `acquire()` is True,
  so `_enrichment_lease_holder` (Redis) is never reached in the lab.
- `Knowledgebase.StructurePublished`: no Go writer (grep); the labdata import drops the column; the masked-column
  mechanism (`narrow_models`, canonical_answer.py:167) reads `information_schema` at worker start.
- Serena was not used. Codex launched it (an untracked `.serena/` appeared in the worktree during the run). Method
  values were checked with grep (literals) as stated above.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | should-fix (Medium), regression | `web/src/pages/next-chats/chat/chat-box/next-multiple-chat-box.tsx:169-186` | The multi-model card's Apply is a second PUT caller. It still sends `removeUselessFieldsFromValues(values)`, which **omits** a switched-off sampling key (temperature, top_p, presence/frequency penalty, max_tokens). With the new Go PUT merge (chat.go:938, `mergePutLLMSetting`), an omitted key keeps its stored value, so switching a variable off in the card and pressing Apply no longer removes it. The code comment there ("Replace the full settings object so disabled fields are removed") is now false. The fork does not have this path: it PATCHes with `...omit(values,'llm_id')`. This lab file was changed to use PUT for exactly this replacement. Scenario: the chat stores `temperature: 0.7`; in a card the user switches Temperature off and clicks Apply; the stored chat keeps 0.7 and the next answer still uses it. | Wrap the card's `llm_setting` in `withRemovedLlmSettingKeys` (as `chat-settings.tsx` does), fix the comment, and add a jest cell asserting `temperature: null` in the card's PUT body. | VERIFIED (code read; Codex reports an executed form-helper probe) |
| 2 | nit (deploy procedure, not code) | `revendor_r36.md` §7/§8 | `vision_sidecar` is bind-mounted live from the main checkout, so fast-forwarding main changes the sidecar immediately. Until the api is recreated: (a) the new sidecar sends the RC-12(c) `must_not`, which the old gateway refuses, so **every text retrieval fails**; (b) an answer worker that starts against the not-yet-migrated schema masks `knowledgebase.structure_published`, so agentic turns that read it fail (the A2 cell). The implementer documented the coupling. The order must also hold for answer workers, not only the ingestor: no chat or retrieval traffic between the fast-forward and the api recreate, and the column checked before workers restart. | Run the deploy runbook with the api quiesced across fast-forward → recreate, or recreate the api in the same step. | VERIFIED (canonical_answer.py:167-195; shapes.go:534-560) |
| 3 | nit, new | `internal/entity/dataset.go:190` | `StructurePublished` is `type:longtext`; the fork declares `TextField(null=True)` (MySQL `TEXT`, db_models.py:1317). This is harmless in the lab: no Python migration runs there, and nobody writes the column. Against a database the fork migrated first, Go AutoMigrate would ALTER `TEXT` to `LONGTEXT`. | Optional: `type:text` to match the fork, or leave it and note the choice. | VERIFIED (code read), impact SUSPECTED |
| 4 | nit, process | `docs/develop/go_lab_rebase_prompt.md` | The implementer lists invariant lines still owed for the RC-12(c) leaf flag, the RC-40 index set and the RC-37 PUT merge (§7). Without them, the next rebase can drop the Go side of a wire contract unnoticed. | Add the three lines before merge (step 12). | VERIFIED (self-reported, file diff) |

No blocker found.

## Verified clean

- **task_executor.py hand merge (focus 1).** The lab-versus-fork delta was compared line by line at the old base
  (9b5b747 against lab 002430983) and at the new base (22bb64331 against the lab HEAD). The deltas are identical
  except the 7 lines that thread `report=None, progress_callback=None` through `_build_vision_units`, which
  `build_vision_points` passes. The skip message moved into `_build_vision_units` and fires right after
  `_load_region_vision_units`, as before.
  - All fork additions are present: the `_encode_vision_units` split, the `object_name`, the inv-227 mother vectors,
    `ChunkService._create_mother_chunks`, the RC-41 settle, and the inv-230 kb_id on `get_task` and the pipeline log.
  - The fork's B2 backfill calls `_build_vision_units(task, binary, chunks)`, which still works through the defaults:
    `region_skip_message(None)` returns "" and `report=None` is handled.
- **Manifest lab_change entries (focus 2).** For all 9, the sha256 equals the file, the fork_sha256 equals the
  22bb64331 blob, and the lab delta is unchanged from r35 except in task_executor.py. task_handler.py: the fork
  changed and the lab delta (4 lines) is preserved.
- **shapes.go (focus 3).**
  - The clause is admitted only with key `knowledge_graph_kwd`, `match.any` exactly `["entity","relation"]` in that
    order (`STRUCTURE_GRAPH_ROW_KINDS`), strict object keys, once.
  - It is required on the text and S16 leaves; no vision, hydration, group or section leaf accepts it.
  - Length equals `want`, so no extra clause gets through.
  - Every fork text leaf comes from `retrieval()`, which always adds the clause.
- **No composed kinds list.** No fork `retrieval()` caller passes a `must_not` naming `knowledge_graph_kwd`. The
  callers that pass one use only `{"exists": "compile_kwd"}`: chunk_api.py:623, dataset_api_service.py:2233,
  harness tools navigation.py:1416 and search.py:171/236. So the composed clause is always exactly
  `["entity","relation"]`, never the 3-kind form the fork's composition allows.
- **forkindex.** The three RC-40 fields equal the fork's `TEXT_FILTER_INDEX_FIELDS` (qdrant_conn.py:67-80) with the
  same KEYWORD schema.
- **labdata drop and nullable StructurePublished.**
  - `json:"-"` with a nullable pointer; the only new fork db_models field in this range is this column.
  - No new fork table, so no `schema_unclassified` at worker start.
- **RC-67.** "The plan holds a StepReset" equals the fork's `reparse_needed` on every branch (see Impact checked).
- **chat.go PUT merge.**
  - `mergePutLLMSetting` is a faithful port of `_merge_put_llm_setting`: pair replacement, `_enabled` drop, null
    removal except for pair keys.
  - Only a PUT's submitted pairs are normalized, as in `_normalize_vision_model_pairs(submitted=...)`.
  - `llm_id` resolution sees the merged map, as the fork's `effective_llm_setting` does.
  - Validation skips nulls on PUT only; PATCH is unchanged.
- **Web chat-settings and RC-36 (focus 4).**
  - `onSubmit` matches the fork's (`withRemovedLlmSettingKeys`, the alpha rule). Removing `mergeChatLlmSetting` is
    correct now that the server merges.
  - Every fork `nullish()` key on a single line is also nullish in the lab form schema; the lab has one extra,
    `vision_adaptive_scope`.
  - Deploy coupling (web together with Go) is documented.
- **Goldens (focus 5).**
  - D1: the 10 derived cases are configuration variants of the same `retrieval()` path, and the derivation rule
    reproduces the 13 recorded cases exactly. The gateway test would reject the clause on any S29/S30/vision body,
    so a mis-derived body cannot pass silently. This remains a coverage limitation, not a defect.
  - D2: the gateway shapes did not change. Codex probed that repeated requests skip the database lookup through the
    worker cache. No behaviour change found, but the exact cause per recording is not established.
  - D9: digest-only.
- **canonical_enrich reduced wrapper (focus 6).**
  - Cap 0: `lab_take_call` refuses before any call, sets `stopped_at_cap`, and does not count an error.
  - Cap N: a call is counted only after the fork's own bound accepts it.
  - A real-call `error` is counted; after it the fork's per-lane `stopped` blocks further calls; a refused call is
    not counted as an error.
  - The 6-argument signature matches the fork (artifact_enrichment.py:1047).
  - With `stats.stopped` removed, "stop after an error" is now per lane invocation, not per EnrichRun. The lane runs
    once per document run (task_handler.py:809), so the behaviour is the same.
- **Validator.** Only the `update_document` digest moved; Codex re-ran route-digest verification successfully.

## Tests touched

- Go: forkquery `gateway_test.go` (structure-row cells), labdata `columns_test.go`, forkindex `gateway_test.go`,
  forksettings `document_patch_rc67_test.go` plus the golden, dao `knowledgebase_structure_published_test.go`,
  service `chat_put_llm_setting_merge_test.go`, `chat_vision_model_pairs_test.go`, document
  `reparse_rc65_test.go`.
- Sidecar: `test_canonical_enrich.py`, `test_canonical_answer.py` (A1/A2), `test_canonical_query.py`,
  `test_vendor.py`, `test_fork_embedding_check.py`.
- Web: `llm-setting-put-body.test.ts`, `chat-settings-save.test.tsx`, `form-schema.test.ts`.
- Gap: no test covers the multi-model card's PUT body (finding 1).
- Not re-run by the reviewer: Codex ran the enrich wrapper tests (7/7) and the route digest; its validator suite hit
  sandbox temp-dir errors.
- Focus 7 (unrun pins): of the 15, the only one that covers code the lab executes is
  `test_structure_rows_excluded_inv229`. Its effect is covered by the recorded worker bodies and the forkquery cells.
  The RC-43/44 enrichment changes in task_handler (stage progress, `lock_value`) do run in lab enrich mode. Their
  fork pins need Redis, but the lab lease stub accepts the new kwarg and progress is only recorded. Gate 8's stub
  enrichment run is the remaining exercise.

## Verdict

**SHIP WITH FIXES.** Fix finding 1 (card Apply PUT body) before merge. Findings 2-4 are deploy and record items.
Remaining risk: gate 8 (live ingest and stub turns) has not run. It is the only end-to-end proof of the
`task_executor` threading and the new `must_not` against the real gateway. The deploy window in finding 2 is a hard
outage (all text retrieval refused) if the order slips. All findings are regressions of this branch except 2 (a
property of the live bind mount, pre-existing class).
