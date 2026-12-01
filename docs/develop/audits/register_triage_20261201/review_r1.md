# Review r1: register triage 2026-12-01

Reviewer: codex gpt-6.2-sol (profile: default). Exit 0, CodeGraph index up to date at 874e73f00, tree unchanged
(`git status --short` shows only the pre-existing untracked paths). The Codex findings were re-verified by the
invoking reviewer at the cited lines; reviewer-own findings are marked (R). Overall verdict: **REVISE**.

## Impact checked (D sample, 37 rows)

| Rows | Tool | Result |
|---|---|---|
| RC-56, 66, 248, 268, 317 (not vendored) | manifest.json `files` (1,386) scan; `ls test/testcases` | absent; hold |
| RC-39, 155 (prod-only) | codegraph explore + forkrun/sidecar.go:131, visioncanonical/process_linux.go:16 | per-call children, process-group kill; hold |
| RC-58, 110, 245 (prod-only) | register 1968-1975, 2355-2360; `ls docs/develop/vision_rag_rebase_prompt.md` (absent); manifest | hold |
| RC-63 | Grep canonical*.py: query.py:662, answer.py:346 refuse a live Redis; bootstrap.py:443,549 Closed() | hold (enrich/abstain not separately read) |
| RC-105 | vendor task_executor.py run_vision_sidecar reads module `has_canceled` (patched, bootstrap.py:456,552); catch at +92 | hold |
| RC-97, 291 | internal/service/dataset/crud.go:554-621, 735-763, 1105 | hold, RC-97 evidence wrong (F-9) |
| RC-330, 261, 318, 254, 221 | router.go:349, 396-398; chat_fork.go:363-364; canonical_answer.py:307 (`api_apps_imported`) | hold |
| RC-78, 297, 339 | Grep vendor importers; canonical_enrich.py:848-864 | hold, evidence method wrong (F-9) |
| RC-7, 20, 72, 76, 77, 80, 176, 177, 178, 179, 180, 337, 375 (Codex) | codegraph callers (doc_upload_and_parse, ExcelProcessor, queue_tasks, run_graphrag_for_kb, CreateCommit, delete_user_data, RAGFlowMinio, moveIntoFolder, cleanup_partial_document_index, UpdateForkDataset) | hold; RC-80/178/179 evidence to replace |
| RC-130 (Codex) | `codegraph callers __images__ --file deepdoc/parser/pdf_parser.py` -> rag/app/naive.py:996 (and book.py:41, paper.py:42, ...); canonical_bootstrap.py:511 `build_chunks` | **wrong D** (F-1) |
| RC-197 (Codex) | codegraph callers UploadFile, UniqueFileName | **wrong D** (F-2) |

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE | Sev / status |
|---|---|---|---|---|---|---|
| F-1 | RC-130 | D -> C | The "not run" absence is false: canonical index chunking calls the vendored PDF parser transitively, and a raster exception before the first page leaves `page_images` empty, so `len(self.boxes)==0` and the zoomin retry fires. | vision_sidecar/canonical_bootstrap.py:511 `ChunkService(context).build_chunks`; vendor rag/app/naive.py:996 `self.__images__`; deepdoc/parser/pdf_parser.py:1843-1848 (loop), :1890-1891 (catch), :1969, :1983-1984 (retry) | table row, D count; re-check rows that rest on "lab parse is Go native" (RC-124 reach, RC-344 vendored half) | Medium, VERIFIED |
| F-2 | RC-197 | D -> C | Go names uniquely instead of refusing, but per file in its own transaction; a 255-rune name collision makes `UniqueFileName` fail after earlier files of the request committed, which is the entry's defect. | internal/service/file/file_upload.go:81, :153-185; internal/common/app_name.go:110-112 | table row, D count | Medium (edge input), VERIFIED |
| F-3 | RC-255 | A unsupported | `expand_vision_hits` runs only with `vision_answer_expansion` on and multimodal answer off; the documented TCM dialog has expansion false and multimodal true, so the census-use claim for this branch is not shown (shown for one documented dialog of 18; the others are unread). C unless a census dialog enables expansion. | vendor api/db/services/vision_pipeline.py:5642-5644 (`if not expansion_enabled or multimodal_final_answer_active: return False`); dialog_service.py:1380-1385, :2129-2135; audits/vision_critical_path_20261018/w2a/chat_calls.md:14-16 (TCM row read 2026-10-19) | A list, README | Medium, VERIFIED |
| F-4 | RC-256 | A unsupported | The grounding call is wall-clock bounded inside the relay window; the dialog chat model resolves through the CHAT type, not the CV `GptV4` retry path the fix covers. Same gap as F-3. | canonical_answer.py:493-508; dialog_service.py:1283-1306; vision_pipeline.py:6122-6160 | A list | Medium, SUSPECTED (branch selection for the grounder not fully traced by the invoker) |
| F-5 | RC-157 | Keep A; fix the rationale | Prod fixed it (`File.id != folder_id` on the sub-folder query), so "fork degrades" is stale and the lab is plainly worse than prod. The row waives the rubric's census clause (no web caller of `/changes`); say so as an explicit operator-visible exception. Fatal crash needs a client holding the request for minutes (each level is one DB query; ctx cancel unwinds because DAO errors are dropped): mark the crash SUSPECTED, the unbounded recursion VERIFIED. | ragflow_p1 api/db/services/file_commit_service.py:433-437 (fix 563608d33, 2026-11-18, found with `git log -S`); lab internal/dao/file.go:378-382, file_commit.go:1530-1545; user.go:232-233 self-parented root; handler/file_commit.go:554 | README A text | Low (text), VERIFIED |
| F-6 | RC-68 | C -> B (P-SYNC) | WebDAV (5 census connectors) filters by window and silently skips a failed download; the window then advances, so the file is never retried unless modified. Google Drive filters by window too. The row's "webdav re-fetch by fingerprint" note is wrong. The syncer process has no fork admission pool by design, so fork-profile parses from it are refused today; P-SYNC lifts that and writes this code (RC-139 precedent). B at minimum; A if the syncer already writes fork-profile datasets today (not traced beyond admission). | internal/ingestion/forkrun/admit.go:23-27, :88-91; internal/syncer/connector/webdav.go:204-213; google_drive.go:1206-1208; internal/service/sync_task_service.go:93; dao/sync_task.go:414-422 | table, B list | High, VERIFIED |
| F-7 | RC-266 | C -> B (P-RC267) | Prod fixed RC-266 (b92b6e154) and prod's RC-267 step 4 (6a21c9db9) edits the per-KB loop that fix introduced in search.py, so the P-RC267 re-vendor must carry it. Lab vendor still reads stages once. | ragflow_p1 `git show 6a21c9db9 -- rag/nlp/search.py` (group_kb_ids loop); docs/develop/audits/rc267_step4_lab_enum_20261201/step4_files.txt (`M rag/nlp/search.py`); lab vendor rag/nlp/search.py:601 | B list | Medium, VERIFIED |
| F-8 | README "C on a census-used path" | Rebuild the list | About 27 further OPEN C rows cite an in-use census row (vision RAG, PDF, artifact enrichment, refine_multiturn, connectors, rf-chat routes): CAND-1, RC-4, 43, 57, 68, 101, 103, 111, 124, 132, 133, 137, 148, 172, 236, 272, 286, 293, 294, 301, 308, 336, 344, 345, 346, 351, 373 (some, e.g. RC-272, 286, cite use of a neighbouring route only). RC-370 is in the list but its census says "no use" (Ask). | merged rows filtered on positive census lines; README.md:109-115 | README | Medium, VERIFIED |
| F-9 | D evidence method (RC-78, 80, 97, 178, 179, 339) | Keep D, replace the cited absence | "No canonical*.py imports X" is not reach evidence: modes load task_executor, task_handler, document_service, dialog_service, which import file_service (dialog_service.py:39), memory_message_service (task_executor.py:57), graphrag, MinIO. The absence that holds is the call. RC-97 cites `DropChunkStore` by kb_id, which runs only for `forkProfile == nil`; fork datasets delete by doc_id, and D holds because no canonical mode writes kb-scoped vector-less rows. RC-178: Go does serve `/datasets/:id/commits` (router.go:512), D holds on target refusal. | vendor api/db/services/dialog_service.py:39; rag/svr/task_executor.py:57; crud.go:617-621, :1105 | table evidence | Medium, VERIFIED |
| F-10 | RC-103 (R) | C, rationale missing | Lab-only Go defect: 64 KiB stderr cap fails a range with ErrLimit, and vendor `id2image` logs a traceback per undecodable image via the root logger's last-resort stderr handler. Lab worse than prod on vision ingest. Under the RC-157 standard it would be A; under clarification 3 (precondition) C. Record the call explicitly. | internal/ingestion/forkrun/sidecar.go:55; internal/visioncanonical/caller.go:96, :111; vendor rag/utils/base64_image.py:212 | table note | Medium, VERIFIED (volume needed to overflow not measured) |
| F-11 | RC-293, RC-294 (R) | RC-293 C -> UNSETTLED; RC-294 reach unknown -> vendored-run | RC-293: reach "unknown", Go forkeval analogue unverified, and it sits on /eval/citation_feedback, which rf-chat calls; the rubric makes that UNSETTLED. RC-294: settled by F-1's chain, `_naive_vertical_merge` runs on the naive PDF path; C on a used path stands, reach label wrong. | vendor rag/app/naive.py:1019; table rows | table | Low, VERIFIED |
| F-12 | RC-106 | Keep C; fix the reason | Codex proposed A (a lab API run stored a literal `\n` and lost every `n`). The lab web form converts a typed `\n` to a newline, so only a mistaken API client reaches it; rf-chat does not set delimiters. C (precondition) holds, but the row should cite the form conversion. | p2b_live/results.md:28-33; web/src/components/delimiter-form-field.tsx:23-31 | table note | Low, VERIFIED |
| F-13 | RC-369 | Lead decision | Codex proposed A: deterministic, on the census chat path, the register names a fix direction (clarification 3 wording). Counter: shared with prod, only the first deltas, prod's fix design open. The rubric reads both ways; record the call. | vendor dialog_service.py:5025-5036; register:5778-5786 | table note | Low, SUSPECTED (classification) |
| F-14 | Q5 RC-372 | Keep C, correct the trigger | Fork-profile turns branch before the native loop and persist the partial on a generate error; only native Go-profile sessions lose the partial turn (save only when `!answerIsError`). The row's trigger should name native-profile chats in go-live scope. | internal/service/chat_session.go:1281-1295, :1398-1419; chat_fork_stream.go:235-241; canonical_answer.py:689-690 | table trigger | Low, VERIFIED |
| F-15 | README upstream re-check | 33 -> 37 | Final table flags RC-100, 331, 334, 349 too (twin overrides). | merged rows | README:135-137 | Low, VERIFIED |
| F-16 | segment.py / merge.py assurance | Wording | merge.py prints errors after writing artifacts and does not exit non-zero; README says it "asserts". Passes today. | merge.py:32-63; README:16-18, 30-31 | README | Low, VERIFIED |
| F-18 | RC-115 (Codex) | Trigger already met; re-check state | The trigger is "invariant 231 re-vendored", and the vendored grounding waves already replan a fragment whose images all failed to load as a text fragment. The row may be DONE. | vendor api/db/services/grounding_waves.py:214-236 (`NO_IMAGES` -> `_replan`) | table row | Low, VERIFIED |
| F-19 | RC-108 (Codex) | Carry | Codex: the continuation step selects next-page evidence even when the continuation is on the same page; wrong-answer consequence unverified. No class change. | vendor vision_pipeline.py:4456 (`extend_with_continuation_chunks`) | table note | Low, SUSPECTED |
| F-20 | RC-368 (Codex) | Census line incomplete | The helper also serves native Go chat (`chat_pipeline.go:2932`, cited in the row's own evidence), not only Ask; "no use: Ask 0" understates reach. C stands (exotic entity shapes). | internal/service/citation_text.go:33-140 <- chat_pipeline.go:2932 | table census | Low, VERIFIED |
| F-17 | B rows RC-333, 342, 357 | Notes | Overlaps real. RC-333: name the point-completeness acceptance case; RC-342: plan mode supplies no prior tasks, so current reach is narrower than stated; RC-357: cite the step-4 enumeration's Go analysis (rc267_step4_lab_enum README:210-226). | canonical_plan.py:183-190; fork_vision_settings.go:417-435 | table notes | Low, VERIFIED |

## Answers to the named questions
- Q1: RC-157 A stands (F-5). RC-255 A not supported by census evidence (F-3, VERIFIED); RC-256 the same gap, SUSPECTED (F-4): the lead re-checks the grounder's branch before demoting it. No further A established;
  RC-103 (F-10), RC-369 (F-13) and RC-106 (F-12) are the candidates the lead must decide on.
- Q2: 37 D rows sampled (5 not-vendored, 5 prod-only, 27 vendored-not-run/go-lab/other across batches 1-6, calib and twins); 2 wrong (RC-130, RC-197); 6 hold with wrong evidence (F-9).
- Q3: Q8 sound for the session/completion routes; the conversation count cannot speak for stateless
  OpenAI-compatible calls, so RC-371's "route 0" leans on rf-chat's route list, not the census. RC-372: F-14.
- Q4: none of the 29 meet A outright; the list itself is incomplete (F-8).
- Q5: RC-68 B (P-SYNC, F-6); RC-372 C with a corrected trigger (F-14).
- Q6: all seven overlaps real (RC-139 chat_fork.go:392-394 refusal; RC-332 forksettings/dataset.go:380-383; RC-333 fork_vision_settings.go:417-435; RC-342 task_service.py in step4_files.txt; RC-357/376 step-4 enumeration README:210-226); add RC-266 (F-7) and RC-68 (F-6, P-SYNC).
- Q7: table.md regenerates byte-identically; 392 unique ids; README final counts match; 18 overrides intended.
  register_stale spot checks RC-61, PB-4, RC-217 (reviewer) and RC-21, RC-135, RC-154 (Codex) hold.

## Verified clean
- Q7: merge.py on a copy of raw/ regenerates table.md byte-identically; 392 unique ids; README final counts (166 DONE,
  A 3, B 7, C 123, D 90, UNSETTLED 1, parent 2) match; the 18 duplicates are exactly the 3 lead + 15 twin lines.
- The seven B overlaps (Q6). The D rows marked "hold" in Impact checked. register_stale RC-21, 61, 135, 154, 217, PB-4.
- Canonical-mode facts the D rows lean on: canonical_index.py:521 / canonical_query.py:609 force Qdrant;
  canonical_plan.py:411-418 refuse raptor and structure_compile; canonical_answer.py:307 refuses api.apps.

## Tests touched
None (audit deliverable; read-only review).

## Verdict
REVISE. The two wrong D closures, the unsupported RC-255 (and likely RC-256) A rows and the RC-68/RC-266 reclassification change
the class lists; the rest are evidence and README corrections.
