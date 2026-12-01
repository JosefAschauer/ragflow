# Register triage pass, 2026-12-01 (lab, classes A-D)

Item 1 of the go-live-first order (`handover_20261201a_lab_next.md`; operator 2026-12-01; memory
`feedback_lab_triage_classes.md`). Every entry of `docs/develop/production_bug_register.md` at `874e73f00` gets a lab
state and, if open, one class:
- **A:** fix before go-live.
- **B:** ride along with a go-live package.
- **C:** after go-live, with a re-check trigger.
- **D:** close, with reach evidence.

Files:
- `table.md`: one row per id, with evidence, trigger and seed check.
- `facts.md`: the rubric and hard facts given to the classifiers.
- `raw/`: the inventory (`records.json`) and every classifier output.
- `segment.py`, `merge.py`: the inventory and merge scripts.
- `review_r1.md`: sol review round 1 (REVISE), applied as described below.
- `review_r2.md`: sol review round 2, the cap. Codex said REVISE; the reviewer's verdict after checking the code was
  APPROVE WITH CHANGES, conditional on G-1. The lead applied G-1..G-10 and G-12 without a third round
  (`raw/out_zzzz_lead3.jsonl`). G-11 stays: `merge.py` writes `table.md` and `merged.json` before it exits non-zero
  on an error. The remaining risk is recorded in the Caveats.

## Method

1. **Inventory.** `segment.py` splits the register into one record per id: 377 RC ids (RC-232 also as 232a/232b),
   5 PB entries and 8 un-numbered candidates (CAND-1..8 in register order), 392 records in all. Every RC and PB id is
   present: the script prints MISSING for any id from RC-1..377 or PB-1..5 it does not find. Nested children carry
   their parent's head as context. 136 records have no lab status line, which matches the "about 135" of
   `readiness_20261107/recheck_20261123.md`.
2. **Census Q8 settled** (see below).
3. **Classification.**
   - One calibration slice of 20 records, checked by the lead against source, plus five rubric clarifications.
   - Six parallel classifiers (sonnet) then covered the other 372 records.
   - D needs a cited absence; otherwise the entry is UNSETTLED.
4. **Go-twin check** (`raw/out_zz_twins.jsonl`). 13 D verdicts closed a Python entry on "Go owns the route" without
   checking the Go code for the same defect. One classifier checked those Go analogues, plus the 2 UNSETTLED entries.
5. **Review r1 (sol, REVISE).** The main finding, F-1/F-9, was that "no `canonical*.py` imports module X" and "the
   lab parse is Go native" are not reach evidence:
   - the modes load vendored modules that import others transitively;
   - the fork-profile parse runs the vendored parsers (`canonical_bootstrap.py:511` → vendor `rag/app/naive.py:996`
     → deepdoc `pdf_parser`).

   Every D or C row resting on that argument (67 rows) was re-checked by **call path**: `codegraph callers` walked up
   from the defective symbol to a canonical mode entry, or to a cited guard (`raw/out_zz_recheck1.jsonl`,
   `raw/out_zz_recheck2.jsonl`). Import-only edges and codegraph name collisions were excluded. Result: every D kept,
   reach labels and evidence corrected where needed, RC-115 found DONE (vendored fix present), RC-256 A → C. The
   lead's decisions on the other findings are in `raw/out_zzz_lead2.jsonl`.
6. **Merge in code** (`merge.py`).
   - Lines from `raw/out_zz*` files override the batch line, applied in file-name order. Any other duplicate, or any
     unknown or missing id, is an error, and the script exits non-zero on errors.
   - Schema checks: B has a package, C a trigger, D evidence.
   - Final run: 392 rows, 97 override lines, no errors, exit 0.

## Census Q8: rf-chat is an API-token client (settled)

- **Calls.** rf-chat (`/home/jo/rf/rf-chat`, live `rf-chat-gui`, `RAGFLOW_API_KEY` set, base
  `http://ragflow_test:9380`) sends `Authorization: Bearer <tenant API key>` to:
  - `/api/v1/chats` and `/chats/{id}`;
  - `/chats/{id}/sessions` (CRUD, messages) and `/chats/{id}/completions`;
  - `/datasets`, `/datasets/{id}/documents` (+ `/parse`) and `/datasets/{id}/gold_cases`;
  - `/documents/images/{id}` and `/documents/{id}/preview`;
  - `/eval/citation_feedback`.
- **Never calls:** the OpenAI-compatible routes, Ask/search, `/retrieval`, agents or chatbots (source sweep of
  `rf_chat/` and `frontend/src`).
- **Why `api_4_conversation` is empty.** In the fork the session routes write `conversation`
  (`api/apps/restful_apis/chat_api.py:1209-1236`) and the completions alias forwards to `session_completion`
  (`backward_compat.py:106-118`). That explains `api_4_conversation` 0 against `conversation` 129 in 90 days.
- **Consequence:**
  - The API-token chat, session and completion routes are in census use.
  - The OpenAI-compatible and Ask routes are not. Their verdicts (RC-354, RC-367..371) rest on rf-chat's route list,
    not on a census count: the conversation count cannot see stateless OpenAI-compatible calls.
- **Caveat:** whether all 129 conversation updates came from rf-chat (rather than the web UI) is not separable from
  MySQL.

## Result

392 records: **167 DONE** (fixed and deployed in the lab, or closed there with evidence) and **225 OPEN**:

| Class | Count | Ids |
|---|---|---|
| A | 2 | RC-103, RC-157 |
| B | 9 | P-RC267: RC-266, RC-267, RC-332, RC-333, RC-342, RC-357, RC-376; P-SYNC: RC-68; P-XLANG: RC-139 |
| C | 123 | see `table.md`; 55 of them sit on a census-used path (listed below) |
| D | 87 | vendored, no mode call path 46, Go route 25, vendored with the branch guarded off 4, prod-only 5, not vendored 5, lab harness 2 |
| UNSETTLED | 2 | RC-328 (container entry; its candidates sit in two ragflow_p1 audit files, not split into RCs; no lab reach named); RC-97 (review r2 G-1, below) |
| parent | 2 | RC-12 (one unrun post-deploy verification turn), RC-232 (232b parked, C) |

### Class A

Both are lab-only Go defects where the lab is worse than production, each with a small fix.

- **RC-157 (lead decision):** the uncommitted-changes scan recurses without bound on a tenant root folder.
  - **Code:** `ListFolderByParentID` lacks `id != parent_id` (`internal/dao/file.go:380`, against `:373`). Roots are
    self-parented (`user.go:232-233`), and `collectAllFilesRecursive` recurses into the result
    (`internal/service/file/file_commit.go:1538-1541`). Routes: `router.go:492,505`.
  - **Production:** fixed 2026-11-18 (ragflow_p1 `563608d33`, `file_commit_service.py:433-437`).
  - **Census exception:** neither the web nor rf-chat calls `/changes`, but any authenticated client can. The lead
    waives the census clause for an availability defect reachable by every user. This exception is explicit.
  - **Confidence:** the unbounded recursion is VERIFIED. The process crash is SUSPECTED: it needs a client that holds
    the request, because a cancelled context unwinds the recursion (the DAO errors are discarded).
  - **Fix:** the filter, plus a pin with a self-parented root.
- **RC-103 (lead decision on review F-10):** stderr overflow fails a good parse.
  - **Code:** a sidecar run's stderr is capped at 64 KiB (`internal/ingestion/forkrun/sidecar.go:55`,
    `MaxStderrBytes: 64 << 10`). An overflow fails the range with `ErrLimit` even when the run succeeds
    (`internal/visioncanonical/caller.go:96,110-111`). The vendored `base64_image.py:212` logs a traceback per
    undecodable image (`logging.exception`), and in index mode fork logging goes to stderr (register entry).
  - **Effect:** a document with many undecodable images fails ingestion in the lab and succeeds in production, on the
    census-used fork PDF/EPUB ingestion path. The plan admits only naive/general PDF and EPUB
    (`canonical_plan.py:391-398`); the picture parser is not admitted. The mechanism is verified in code; how often it
    happens is unmeasured.
  - **Rubric exception:** the effect needs a precondition (many undecodable images in one document), which rubric
    clarification 3 would class C. A is an explicit lead exception, scoped to admitted vision PDF ingestion, because
    the failure is deterministic once the precondition holds and the lab is worse than production there.
  - **Fix:** log decode failures without the traceback, or route sidecar logging to a bounded handler.

Withdrawn A overrides: RC-255 and RC-256. Production fixed both on 2026-11-28 (invariant 277), but the lab shows no
harm, so both are C.
- **RC-255:** expansion runs only with expansion on and multimodal answering off (`vision_pipeline.py:5642-5644`).
  The documented TCM dialog has the opposite settings; the other 17 dialogs are unread, and the trigger names that.
- **RC-256:** the grounder itself is bounded by a wall-clock `asyncio.timeout` (`vision_pipeline.py:6122-6155`). The
  entry's own path, `expand_vision_hits` → `describe_with_prompt` (`:6302-6309`), has no wall-clock bound, so a cut
  there is possible, but only with expansion on, which the one dialog read does not use.
- The trigger of both, and of RC-252, RC-254 and RC-257, is the invariant-277 re-vendor.

### Class B

- **P-RC267:**
  - RC-267 and RC-376: seeded, confirmed.
  - RC-266: production `b92b6e154`. Step 4 edits the same per-KB loop in `rag/nlp/search.py`, and the lab vendor
    still reads the stages once at `search.py:601`.
  - RC-332: the Go `stripProvider` at `internal/forksettings/dataset.go:381` repeats the `@` cut.
  - RC-333: the point-completeness case of `planForkVisionSteps`, `fork_vision_settings.go:419-427`.
  - RC-342: the `task_service.py` reuse gate. Reach in plan mode is narrower than in production.
  - RC-357: production's settings code, re-vendored by the package (step-4 README:210-226).
- **P-SYNC:** RC-68. `CompleteSyncTask` advances the poll window past errored files (`dao/sync_task.go:419`). WebDAV
  filters by window and silently skips a failed download (`webdav.go:204-213`), and so does Google Drive
  (`google_drive.go:1206-1208`). The census has 5 webdav and 1 google_drive connectors. It would be A if the syncer
  already wrote fork datasets, but admission refuses them today (`forkrun/admit.go:23-27`).
- **P-XLANG:** RC-139. The budget and delivery renders diverge under `cross_languages`, which `chat_fork.go:392`
  refuses today.

### D, by evidence type

- **Vendored, no mode call path (46).**
  - Each was checked by walking callers up from the defective symbol: the chain ends only in API route modules,
    `admin/server`, scripts, the Python syncer, or `TaskHandler.handle`/`do_handle_task`.
  - The modes call only individual handler methods (`_build_toc`, `_run_artifact_enrichment`, `_run_visual_graph`,
    `run_vision_sidecar`, `build_chunks`).
  - RAPTOR and structure_compile are also refused at `canonical_plan.py:411-418`.
- **Go owns the route (25).** A cited `router.go` line or Go function. A Go-twin check was run on the 13 rows whose
  classifier flagged the Go side as unexamined (no-twin citations in `raw/out_zz_twins.jsonl`); the other Go-route
  rows cite the Go behaviour in their own evidence.
- **Vendored, branch guarded off (4):**
  - RC-63: Redis is closed (`canonical_bootstrap.py:380`, `canonical_query.py:662`).
  - RC-76: plan mode's `get_tasks` returns None, so the delete branch never runs (`canonical_plan.py:183-190`).
  - RC-105: `has_canceled` is stubbed to False (`canonical_bootstrap.py:456,552`).
  - RC-337: partial-index cleanup is replaced (`canonical_index.py:509`, installed at `:812`).

  The non-Qdrant adapter rows (RC-73, 74, 75, 79, 81, 82, 86, 89, 91, 94) are counted under "no mode call path": the
  modes force `DOC_ENGINE_QDRANT` (`canonical_index.py:521`, `canonical_query.py:609`) and never call
  `init_settings()`, the only place the other adapters are built.
- **RC-97 moved D → UNSETTLED (review r2 G-1).** The Python route is not served. But Go deletes a fork-profile dataset's
  rows by `doc_id` only (`crud.go:1099-1106`; the drop by `kb_id` runs only for `forkProfile == nil`, `:617-621`).
  Whether the lab writes rows without a document `doc_id` into the shared store is unchecked, so a Go twin is
  possible.
- **Not vendored (5).** Absent from `manifest.json` `files`.
- **Production-only (5).** RC-39, 58, 110, 155 and 245.
- **Lab harness (2).**
- **Review r1 corrections.** RC-130 and RC-197 moved D → C: the fork PDF parse reaches `pdf_parser`'s retry, and Go
  upload commits each file in its own transaction.

### Go twins found (lab Go form recorded in the existing entry; class C)

| Entry | Go defect |
|---|---|
| RC-100 | the keyword path of `GetDatasetStructure` mislabels kinds |
| RC-286 | admin user delete has no KB lock or re-read |
| RC-320 | metadata config read-modify-write is unlocked |
| RC-335 | dataset delete drops data before a refusable transaction |
| RC-349 | document `parser_config` is written unlocked |

Each row in `table.md` carries the file:line and the trigger.

### C on a census-used path (55; the riskiest C calls)

CAND-1, RC-28, 31, 33, 43, 52, 57, 90, 101, 104, 106, 107, 108, 109, 111, 124, 129, 130, 132, 133, 137, 138, 145,
148, 161, 162, 172, 213, 219, 232b, 234, 236, 255, 256, 272, 286, 293, 294, 295, 301, 307, 308, 311, 312, 313, 314,
336, 344, 345, 346, 351, 359, 369, 372, 373.

Three of these sit only next to a used route, not on the affected branch (review r2 G-3):
- RC-286: the upload route is used, but admin user delete is not counted.
- RC-293: rf-chat's `/eval/citation_feedback` never reaches the weight clamp.
- RC-372: rf-chat's fork-profile turns persist the partial turn.

- **Why C, not A (rubric clarification 3).** Each one is one of:
  - a fork model-behaviour gap shared with production, with no known fix;
  - an unreproduced or suspected defect (RC-108 is SUSPECTED);
  - a precondition, config or observability matter;
  - a bounded latency or liveness effect.
- **Lead decisions:**
  - RC-369 stays C: shared with production, and production's fix design is open.
  - RC-106 stays C: the lab web form turns a typed `\n` into a newline (`delimiter-form-field.tsx:23-31`).
  - RC-372 stays C: fork-profile turns persist the partial turn (`chat_fork_stream.go:235-241`); only native
    Go-profile sessions lose it.
- **RC-28** is a data backfill, which the fresh deployment makes moot (no production data migration, operator
  2026-11-07).

### Seeds

- **Done in the lab:** RC-244, RC-247, RC-249, RC-258 (seeded before go-live) and RC-251 (seeded after go-live).
- **Seeded before go-live, now C:** RC-57 (a silent no-op shared with production), RC-101 (a rare precondition),
  RC-123 (a concurrent-PATCH race on a route rf-chat never calls), RC-104 (observability), RC-255 and RC-256 (see A).
- **Closure checks passed (DONE):** RC-112, RC-113, RC-114.
- **Confirmed:** RC-267 and RC-376 are B; RC-377 is C; RC-252, RC-253 and RC-257 are C.

### Register text stale (the fix is in the lab, the entry says otherwise)

PB-4, CAND-2, CAND-6, CAND-7, RC-6, RC-8, RC-21, RC-30, RC-61, RC-115, RC-125, RC-135, RC-154, RC-166, RC-217. The
register pass adds the lab line.

### Upstream delta re-check (item 2 of the order)

39 open entries carry `upstream_recheck` (ingestion, deepdoc, parser, syncer); `table.md` column "upstream". No entry
was closed on "upstream replaces it".

## Caveats

- **Classifier output.** Classifications come from sonnet classifiers. The lead checked the calibration slice, both
  A entries, the overrides and the D-evidence types. Review r1 sampled 37 D rows (2 wrong, both corrected; the
  call-path re-check then covered all 67 rows that relied on the flawed argument).
- **Unverified deploys.** DONE on dated lab deploy lines was not traced to the live Go binary `27e0bc2b` (not a git
  hash). Vendored-Python DONE rests on the bind-mounted vendor bytes (cited file:line).
- **Drifted line numbers.** Register line numbers drift from the code; the classifiers cited the lines they read.
- **Uncounted use.** The census did not count file-manager use, admin user delete or chunk edits. Verdicts there lean
  on rf-chat's route list.
- **Unread dialogs.** Of the 18 active dialogs, only the TCM dialog's settings were read (RC-255, RC-256).
- **Remaining risk after review r2:**
  - RC-97 is unsettled (pre-existing).
  - RC-103's overflow frequency, RC-157's process crash and expansion use on the 17 unread dialogs are unverified
    (pre-existing).
  - G-11 (`merge.py` writes before it exits) is pre-existing.
  - RC-178's Go-twin absence is suspected, not checked.
