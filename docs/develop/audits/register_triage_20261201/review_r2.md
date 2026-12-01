# Review r2 (final round): register triage 2026-12-01

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.172.0, `-s read-only`, exit 0, 160k tokens). Tree unchanged
afterwards: `git status --short` shows only the pre-existing untracked paths, and the only file in this directory
modified since the review started is this one (`find -newer`). The invoking reviewer opened the cited lines of every
finding (marked (R) where the check was the invoker's own); parts not re-opened are marked SUSPECTED. Codex verdict:
REVISE. Invoker verdict: **APPROVE WITH CHANGES, conditional on G-1** (no other finding changes a class).

## Impact checked

- CodeGraph CLI initialized and used (`callers`, `explore`); Serena reported the vendored task-executor path ignored, so
  vendored dynamic calls were checked in source.
- D sample, 11 rows, all hold: RC-20 (`ExcelProcessor`/`Canvas`/`run_dataflow` -> API handlers, `do_handle_task`),
  RC-63 (`RedisDB`; `canonical_bootstrap.py:380` `redis: {}`), RC-76 (`queue_tasks`; `canonical_plan.py:183-190`
  `get_tasks` returns None), RC-179 (`RAGFlowMinio` <- `StorageFactory`; every mode replaces `STORAGE_IMPL`,
  `canonical_index.py:577` etc.), RC-300 (`load_images_from_urls` <- `Markdown.__call__`; `pin_dns_global` <- API and
  agent tools only), RC-337 (`cleanup_partial_document_index` replaced at `canonical_index.py:509`, installed at :812
  before `run_vision_sidecar` :816), RC-7, RC-72, RC-78, RC-80, RC-105.
- r1 follow-ups: `__images__` <- `naive.Pdf.__call__`; `UniqueFileName` <- `UploadFile`; `deleteDatasetEngineData` <-
  `deleteDataset`; `applyChunkFeedback` <- `UpdateMessageFeedback`; `extend_with_continuation_chunks` <- `async_chat`;
  `planForkVisionSteps` <- `updateForkDatasetVision`; `runProcess` <- `CallIndex`; `collectAllFilesRecursive` <-
  `GetUncommittedChanges` and itself; `replan_as_text` <- `_replan` <- `_image_fragment`.
- (R) merge.py re-run on a copy of `raw/`: exit 0, 392 rows, 97 overrides, no errors, `table.md` byte-identical.
  (R) router.go:359 `/eval/citation_feedback` -> `forkEval.DirectCitationFeedback`; `chunkFeedbackEnabled()`
  chat_session.go:810, no `CHUNK_FEEDBACK_ENABLED` under `docker/` (RC-293 C holds).

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE | Sev / status |
|---|---|---|---|---|---|---|
| G-1 | F-9 RC-97 | FAIL (not applied) | Row is still the batch-2 line; its evidence (`DropChunkStore` by kb_id) runs only for `forkProfile == nil`; fork datasets delete by doc_id (`deleteDatasetEngineData`). r1 suggested D holds because no canonical mode writes kb-scoped vector-less rows, but that absence was not re-checked in r2 and is not cited in the row. Under the rubric an uncited D is UNSETTLED: the lead cites the replacement absence, or RC-97 becomes UNSETTLED (D 87, UNSETTLED 2). | table.md RC-97 row (src out_batch2.jsonl:63); internal/service/dataset/crud.go:617-621, :758-761, :1099-1106 | RC-97 evidence line or class | Medium, VERIFIED (R) |
| G-2 | F-1 RC-130 / F-8 list | FAIL | RC-130 moved D -> C but its census field still says "no effect: dead code, never fires", and it sits on the fork PDF parse (census-used) yet is missing from the 54-row list. | merged RC-130 census; canonical_bootstrap.py:511; pdf_parser.py:1983-1984 | RC-130 census text; add to the list (55) | Medium, VERIFIED |
| G-3 | F-8 list semantics (r1-induced: r1 F-8 itself asked to add RC-286/RC-293 with the neighbouring-route caveat) | FAIL (wording) | Some list members cite use of a neighbouring route, not the affected branch: RC-293 (census route bypasses the clamp, flag off), RC-286 (admin delete uncounted), RC-372 (only native-profile sessions; rf-chat's fork path persists). The list heading "sit on a census-used path" overstates these. | README.md:166-181; rows RC-286, RC-293, RC-372 | README list: mark these as "neighbouring route only" or drop them | Low, VERIFIED |
| G-4 | F-4 RC-256 | FAIL (rationale) | C is defensible, but "the idle bound ... covers a vision model's own retries, so no answer is cut" is stated unconditionally. Two paths reach a CV retry: (a) the grounder, wrapped in a wall-clock `asyncio.timeout(timeout_seconds)` (`_async_multimodal_chat`), so the default idle bound `max(LLM_TIMEOUT_SECONDS, grounding timeout) + keepalive` covers it whatever CV driver is selected (an operator `SSE_IDLE_TIMEOUT_SECONDS` below the grounding timeout breaks this); (b) the row's own path `expand_vision_hits` -> `describe_with_prompt`, with no wall-clock wrapper, so a long CV retry back-off can exceed the idle bound. C rests on (a) being bounded and (b) being off on the only read dialog (same gate as RC-255). Codex additionally says which CV driver a census dialog's grounder selects is unestablished; given (a)'s wall-clock wrapper that does not change the outcome. | README.md:110-111; vision_pipeline.py:6122-6155 (wrapper), :6302-6309 (expansion call); canonical_answer.py:495-515 (reviewed copy of chat_api.py:110-137) | RC-256 row + README | Medium, VERIFIED (R) |
| G-5 | F-3 RC-255 | FAIL (rationale) | Withdrawal sound; the row's "a cut needs both sequential calls near the grounder timeout" has the same flaw as G-4. | merged RC-255 evidence; vision_pipeline.py:5642-5644, 6302-6309 | RC-255 evidence | Low, VERIFIED |
| G-6 | F-10 RC-103 | PASS with wording fix | A acceptable as an explicit lead decision (the row's census says "precondition", which clarification 3 maps to C; README should name it a lead exception as it does for RC-157), for admitted vision ingestion (64 KiB cap, overflow cancels and returns `ErrLimit`; `base64_image.py:212` `logging.exception`). But "vision and picture parse path" is wrong: the plan admits only naive/general PDF with a local layout and EPUB. Frequency is unmeasured (already disclosed). | README.md:97-104; canonical_plan.py:391-398; forkrun/sidecar.go:55; visioncanonical/caller.go:94-111 | RC-103 README/row text | Low, VERIFIED (R) |
| G-7 | F-9 RC-178 | FAIL (evidence) | The row cites router.go:485-498 (folder/workspace routes); the dataset commit routes are router.go:508-519 (`CommitFolderResolver` "datasets" -> Go `CreateCommit`), so the Python `create_commit` is unserved and D holds on "Go owns the route". The specific Go guard Codex cites (file_commit.go:706, `ErrCommitTargetNotLocal`) is a LOCAL-source check, not a knowledgebase-target refusal; whether the Go side repeats the entry's defect was not re-read. | router.go:508-519; handler/file_commit.go:65-100, :194-204; service/file/file_commit.go:700-708 | RC-178 evidence | Low; route VERIFIED (R), Go-twin absence SUSPECTED |
| G-8 | RC-20, RC-300 recheck evidence | FAIL (evidence) | Both D hold. RC-20: "Canvas( built only in canvas_service.py" is false (canvas_app.py:231,391,432,449,717; agent_api.py:489,1033,1051,1247,1594) — all API routes, so D stands. RC-300: says the markdown image fetch "runs on parse", but the plan refuses non-PDF/EPUB parsers; the stronger absence is the admission gate. | raw/out_zz_recheck1.jsonl (RC-20), out_zz_recheck2.jsonl (RC-300); canonical_plan.py:391-398 | two raw lines | Low, VERIFIED (R) |
| G-9 | F-17 RC-333/342/357 | FAIL (rows) | README carries the notes, rows do not: RC-333 row omits the point-completeness case; RC-342 should say plan mode supplies no prior tasks (canonical_plan.py:183-190), not "until the dataset read can fail"; RC-357 row still says the Go path was "not analysed" although step-4 README:210-226 analyses it. B assignments stand. | merged rows; README.md:121-123 | three rows | Low, VERIFIED (R) |
| G-10 | F-19 RC-108 | FAIL (row) | Row omits the mechanism: the continuation lookup always queries `page_num_int = page + 1`, so a same-page successor is never found. C stands. | vision_pipeline.py:4487-4506 | RC-108 evidence/note | Low, VERIFIED (R) |
| G-11 | F-16 merge.py | PASS for the asked change; residual | Exit is non-zero on duplicates/unknown/missing (Codex probes in memory: each returned 1). It still writes `table.md` and `merged.json` before exiting, so a bad input overwrites good artifacts; README does not claim otherwise. | merge.py:51-67 | optional: exit before the writes | Low, VERIFIED (pre-existing, noted in r1 F-16) |
| G-12 | README D evidence types | FAIL (wording) | Counts match (46/26/4/5/5/2), but the "branch guarded off (4)" examples do not match its members (RC-63, RC-76, RC-105, RC-337): RC-76's `get_tasks` guard is missing, and the non-Qdrant adapter example belongs to rows labelled vendored-not-run. | README.md:142-147; reach labels in merged rows | README D summary | Low, VERIFIED (R) |

## Answers

- **R2-Q1.** Applied or answered: F-2, F-5, F-6, F-7, F-11 (RC-293 kept C with a traced, flag-off Go analogue; F-11
  asked UNSETTLED, the answer is evidenced), F-12, F-13, F-14, F-15 (now 39 open upstream flags, matches table), F-16,
  F-18, F-20. Partial: F-1 (G-2), F-3 (G-5), F-4 (G-4), F-8 (G-2, G-3; RC-4 left out correctly, its row says no use;
  RC-370 removed), F-9 (G-1 RC-97 not applied, G-7), F-10 (G-6), F-17 (G-9), F-19 (G-10).
- **R2-Q2.** 11 D rows sampled including RC-76, RC-63, RC-300, RC-337, RC-179, RC-20: all closures hold; RC-20 and
  RC-300 need evidence corrections (G-8). RC-97 evidence still wrong (G-1).
- **R2-Q3.** RC-103 A acceptable as an explicit lead decision under "lab worse than production" on a census-used path,
  scoped to admitted vision PDF ingestion; its own census field says "precondition" (clarification 3 -> C), so the
  README should record it as a lead exception like RC-157 (G-6). RC-157 A acceptable as the explicit, operator-visible census exception; recursion VERIFIED,
  crash SUSPECTED as disclosed; prod guard at file_commit_service.py:435 (line 424 in 563608d33).
- **R2-Q4.** RC-255 -> C sound (documented dialog has the branch off; trigger names it). RC-256 -> C sound in outcome,
  rationale needs G-4. RC-115 -> DONE sound under clarification 2 (grounding_waves.py:214-236, grounding_fragments.py:
  351-357, reached via dialog_service.py run_frag from canonical_answer).
- **R2-Q5.** 392 unique rows; DONE 167, OPEN 225 = A 2, B 9, C 123, D 88, UNSETTLED 1, parent 2; 97 overrides; 67
  rechecked rows (53 D, 13 C, 1 DONE): all match README. 54-row list: all OPEN C, but G-2/G-3. D types: G-12.

## Remaining risk

- RC-97 closure rests on an uncited absence (G-1): pre-existing since r1 (r1 F-9 not applied), not a regression.
- RC-130's stale "dead code" census text and its omission from the census list (G-2): new in r2 (regression introduced by
  the D -> C move). The neighbouring-route members (G-3) are r1-induced, text-only.
- merge.py writes before exiting on errors (G-11): pre-existing.
- Unverified by construction: RC-103 overflow frequency, RC-157 process crash, RC-255/256 branch use on the 17 unread
  dialogs: pre-existing, disclosed in README caveats.

## Verified clean
- merge.py: re-run on a copy of `raw/` gives exit 0 and a byte-identical `table.md`; non-zero exit on non-override
  duplicate, unknown id, missing id (Codex in-memory probes).
- Counts and lists in README match `table.md` (R2-Q5). 11 sampled D closures hold (R2-Q2). RC-115 DONE, RC-255 C,
  RC-157 A, RC-293 C, RC-294 reach, RC-266/RC-68 B, RC-197 C hold.

## Tests touched
None (audit deliverable; read-only review).

## Verdict
APPROVE WITH CHANGES, conditional on G-1 (Codex: REVISE). Apart from RC-97 (cite the absence or move it to UNSETTLED),
no class call changed under verification. Apply G-1, G-2 and G-4 before the register pass; the rest are row and README
wording. Per the two-round cap, the operator decides between applying these
without a further review round and merging with them recorded as gaps.
