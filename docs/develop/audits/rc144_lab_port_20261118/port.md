# RC-144 lab port — vendor closure at fork `488e7379c` (2026-11-18)

Operator, 2026-11-18: "the fix needs to be in" (RC-144, runaway repetition, fixed in production by `5077773b8`, follow-up
`488e7379c`). Worktree `/home/jo/rf/ragflow_go-rc144`, branch `lab/rc144-port`.

## Hard facts (verified this session)

- The lab vendor tree is at fork `22bb64331` (manifest `source_head`). The five fork files RC-144 touches were byte-equal to
  `22bb64331` in the lab (no lab_change). They were not "5077773b8^ plus lab changes".
- Between `22bb64331` and `5077773b8^` the fork has 175 commits. Seven of them touch the RC-144 files: `0a0cdf448` (call-kind
  labels), `348ecb09f` (slice A), `dbac0db8d`, `6165e7991` and `4981c9c21` (S-B), and `8ee245ded` and `4b969adc8` (S-C).
  The RC-144 hunks use symbols those commits introduce (`call_kind`, `unanswered_units`, `render_delivery_reply`,
  `failed_windows`, `common/llm_call_kind.py`). A hand patch onto `22bb64331` is therefore not possible; the port is a
  per-file vendor update.
- Lab reach: the lab answer path is `vision_sidecar/canonical_answer.py` → `dialog_service.async_chat` / `rag_agent`,
  started by Go (`internal/server/api/fork_answer.go`, `internal/service/chat_fork*.go`).
  - The lab's TCM dialog uses `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible`, and the throwaway
    `w2d-s33-music-throwaway` uses `lab-chat-stub@chat-stub@OpenAI-API-Compatible`. Both resolve to `OpenAI_APIChat`
    (read-only lab MySQL), the class that opts in to the in-attempt stop.
- Wire: answer events reach Go as `forkanswer.Event.Data` (`json.RawMessage`, `internal/forkanswer/contract.go:121`). The
  envelope is strict and the payload passes through, so the new keys in dialog_service's events are not refused.

## Method

`vendor_tool.py update --source /home/jo/rf/ragflow_p1 --commit <C> --path …`, iterated in the worktree until the
static-import closure was clean (`plan_update` refuses before writing). First pass at `5077773b8`; final at `488e7379c`
(the prod follow-up, which changes `chat_model.py` and its pins only).

- Name-level closure: 25 files.
- Additions the closure check cannot see, each found by a failing test (port vs. the unported baseline, same files):
  - Test-to-test imports: `test_grounding_route_inv231.py` (new) and `test_dialog_service_final_answer.py`.
  - Tests at `22bb64331` that pin the old behaviour of a moved module: `test_citation_attribution.py`,
    `test_section_evidence.py`, `test_vision_page_image_docs_inv205.py` and `test_section_groups_kb_prompt.py`.
  - Prompt content coupled to the moved code: `rag/prompts/vision_multimodal_grounding.md`, whose rule 23 explains the
    `[Section unit …]` locator lines the new `vision_pipeline` emits. It existed at the old commit, so the closure
    passed it.
  - Behaviour coupled to a file the closure does not name: `api/db/services/follow_up.py` and
    `rag/prompts/prior_section_unit_header.md`.
    - `test_golden_stub_turn_unchanged_under_commit_i` (with its golden added on a scratch copy) still failed in
      `reference`.
    - It passed with all 50 ahead/new fork files overlaid.
    - A delta-debugging reduction (`ddmin.sh`, `ddmin_out.txt`) narrowed that overlay to exactly these two files.
- Stop conditions checked:
  - no lab-changed file is in the set;
  - no third-party dependency change (`pyproject.toml` and `uv.lock` are not in it);
  - `closure.introduced` is empty at every step.

## Closure (34 files)

| File | Before | After |
|---|---|---|
| `api/db/services/answer_faithfulness.py` | `22bb64331` | `488e7379c` |
| `api/db/services/citation_attribution.py` | `22bb64331` | `488e7379c` |
| `api/db/services/dialog_service.py` | `22bb64331` | `488e7379c` |
| `api/db/services/evidence_units.py` | new | `488e7379c` |
| `api/db/services/follow_up.py` | `22bb64331` | `488e7379c` |
| `api/db/services/grounding_fragments.py` | new | `488e7379c` |
| `api/db/services/grounding_waves.py` | new | `488e7379c` |
| `api/db/services/llm_service.py` | `22bb64331` | `488e7379c` |
| `api/db/services/section_evidence.py` | `22bb64331` | `488e7379c` |
| `api/db/services/vision_pipeline.py` | `22bb64331` | `488e7379c` |
| `common/llm_call_kind.py` | new | `488e7379c` |
| `common/text_repetition.py` | new | `488e7379c` |
| `common/token_utils.py` | `22bb64331` | `488e7379c` |
| `rag/llm/chat_model.py` | `22bb64331` | `488e7379c` |
| `rag/prompts/generator.py` | `22bb64331` | `488e7379c` |
| `rag/prompts/grounder_unit_locator.md` | new | `488e7379c` |
| `rag/prompts/prior_section_unit_header.md` | new | `488e7379c` |
| `rag/prompts/section_note_units.md` | new | `488e7379c` |
| `rag/prompts/section_unit_block.md` | new | `488e7379c` |
| `rag/prompts/vision_multimodal_grounding.md` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_answer_faithfulness.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_citation_attribution.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_dialog_service_final_answer.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_dialog_service_prompt_sanitization.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_dialog_service_use_sql_source_columns.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_gaussdb_dialog_sql.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_grounding_route_inv231.py` | new | `488e7379c` |
| `test/unit_test/api/db/services/test_mixed_evidence_grounding.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_rc144_answer_sites.py` | new | `488e7379c` |
| `test/unit_test/api/db/services/test_section_evidence.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/api/db/services/test_vision_page_image_docs_inv205.py` | `22bb64331` | `488e7379c` |
| `test/unit_test/common/test_text_repetition_rc144.py` | new | `488e7379c` |
| `test/unit_test/rag/llm/test_chat_model_rc144_stop.py` | new | `488e7379c` |
| `test/unit_test/rag/prompts/test_section_groups_kb_prompt.py` | `22bb64331` | `488e7379c` |

`vision_sidecar/test_vendor.py` `PER_FILE_COMMITS` pins all 34 at `RC144_COMMIT` with their digests.

## Tests

- **Fork tests (`tests_required`, 243 files, `harness/forktest.sh`, lab image):**
  - Default set (232 files, no network): port 130 failed / 3709 passed / 1 skipped.
  - The unported baseline (the main checkout's vendor, the files it has) gives 132 failed / 3579 passed.
  - New failures in the port: only `test_golden_stub_turn_unchanged_under_commit_i[True|False]`. Their golden
    `inv231_stub_turn_golden.json` is not allowlisted, so it cannot be vendored. With the golden added on a scratch
    copy, the file passes 90/90 (`forktest_golden_with_fixture.txt`).
  - Fixed by the port: 4 baseline failures (`test_gaussdb_dialog_sql.py`).
  - Every other failure is identical in both runs (MySQL in the no-network run, the doc-store import, unvendored
    scripts and fixtures).
- **RC-144 pins:** `test_chat_model_rc144_stop.py` 24, `test_text_repetition_rc144.py` 12 and
  `test_rc144_answer_sites.py` 7 collect, and none fails. `test_grounding_route_inv231.py` 43 collect, and none
  fails.
- **Lab-services set (11 files that import `api.apps`):**
  - Port and baseline both end with "32 tests collected, 8 errors … collection failed" (RC-142 class:
    `KeyError: 'api.apps'`, `NameError: manager`, two `evaluation_api` names).
  - No lab-services test ran in either run, so this set says nothing about the port. The E-turns below are the
    only real-Qdrant check of the moved readers (review r1 F5).
- **Host:**
  - `vendor_tool.py verify` passes.
  - `pytest test_canonical.py test_vendor.py`: 101 passed, 8 skipped. The `PER_FILE_COMMITS` pin is updated.
  - `unittest test_canonical_answer test_answer_stub test_w2a_step0`: 219 OK.
  - pyright lab config: 0/0, with the worktree's `.runtime` linked to the main checkout's for the run.
- **Sidecar lab-runtime suite (41 modules, worktree mounted at `/sidecar`):** 40 OK
  (`sidecar_suite_summary.txt`, `sidecar_suite/`). This includes `test_q1e_prod` after the review r1 F1 pin fix.
  - `test_q1e_window` fails 19 of 48 in the container: `docker: Permission denied` and the network inspect it needs.
    The README states it needs docker and runs on the host.
  - On the host, `test_q1e_window` and `test_q1e_driver` pass 75/75 (`sidecar_q1e_host.txt`).

## Deploy and done criterion (plan, review r1 folded)

The unit tests run with no Qdrant. The Go read gateway (`internal/forkquery/shapes.go`) admits only known query
shapes from the sidecar; any other read fails the whole turn as `gateway_refusal` (precedent: S33,
`audits/vision_critical_path_20261018/w2d/s33_evidence.md`). The review found no new store call statically: the moved
readers' fetch code is unchanged, and `evidence_units`/`grounding_fragments` read nothing. The end-to-end turns are
the runtime check, run before and after the deploy so that existing refusals are separated from new ones.

Paid calls: none. Every chat and grounding call goes to the lab chat stub in script mode (`harness/chat_stub.py`,
`PUT /_run/<run>`). The query embedding and `jinaai/jina-reranker-m0` run on the lab's own services, through the
rerank egress.

Turns (`e2e_rc144.py`, `POST /api/v1/chat/completions` via `127.0.0.1:13000`, token `tcm-copy`, each non-stream and
stream):
- E1, loop, and E2, plain: throwaway chat `966f337eca2d4e2f89ae273e8808daea` (`rc144-e3-stub-throwaway`, dataset TCM
  `415b04a6…`).
  - `llm_id` and `llm_setting.vision_grounding_id` are both `lab-chat-stub@chat-stub@OpenAI-API-Compatible`.
  - `tenant_vision_grounding_id` is `1cf6ecad…`, the same stub. Its `tenant_model.model_type` was set from 1 to 9
    (chat+vision) for this purpose; revert by setting 1.
  - The music chat `4fd968f6…` answers "no relevant content" before the answer call, so it cannot carry E1/E2.
- E3: the music chat `4fd968f6…`, plain stub text, as a second reader check.

Acceptance:
- Every turn ends `outcome final` with `refusals []` in the api's `fork answer turn` line. A refusal the
  before-run lacks is a Go gateway change (a new `leafSpec`): a separately reviewed unit, with a rollback until then.
- On the TCM chat, every turn makes a stub request that carries page images (the grounding call), before and after.
  Without it, grounding was skipped and the text fallback answered.
- E1 after: the answer ends with `render_repetition_notice()`'s text "The answer was stopped because it began
  repeating the same text; it may be incomplete." (`section_evidence.py:722-725`, appended at
  `dialog_service.py:4084-4085`).
  - Before: the existing sentence dedupe already shows one copy, with no notice.
- E2 after: the same answer text as before.

Order:
1. Baseline turns (done; see below). Then rerun the preflight immediately before the merge: no `ingestion_task`
   CREATED/SCHEDULED/RUNNING/STOPPING, and no active `task` row except idle `visual_graph_due` markers.
2. `vision_sidecar` is a directory bind mount of the main checkout, so the merge is live at once. Merge, then
   immediately `docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --force-recreate --no-deps api
   ingestor admin`, back to back: the manifest change moves `manifest_sha256`.
3. After turns, smoke (one retrieval per test dataset), log scan (`byte drift|traceback|panic` in api, ingestor and
   admin), and `/api/v1/system/version` through `:13000` (the handover's open nginx check).
4. Rollback: `git revert -m 1 <merge>` on `spike/go-qdrant-rc1`; it removes the 13 added vendor files and restores
   the manifest. Then `python3 -B vision_sidecar/vendor_tool.py verify`, then the same recreate.
5. Records: register (RC-144 lab status, the fixture-allowlist item), rebase prompt L71, ledger, and a note to the
   prod session.

Follow-ups, not in this unit:
- The vendor allowlist cannot carry test fixtures (`.json`) or scripts. That causes the 2 golden failures above, plus
  7 baseline failures (register item).
- RC-134/RC-136 were "not taken" because they need the inv-231 evidence-unit slice. This port vendors
  `evidence_units.py`, so re-check them.

Evidence files in this folder:
- `update_488e7379c_last_step.json`: the last `update` step's output;
- `closure_paths.txt` (34) and `tests_required.txt` (243);
- `forktest_default_port.txt` and `forktest_default_base.txt`;
- `forktest_labsvc_port.txt` and `forktest_labsvc_base.txt`;
- `forktest_golden_with_fixture.txt`;
- `ddmin.sh` and `ddmin_out.txt`;
- `sidecar_suite_summary.txt` and `sidecar_suite/`;
- `e2e/` (`e2e_rc144.py`, before/after summaries, raw bodies, api turn lines);
- `review_sol_plan.md`.

Tree identity of the test runs (review r1 F7): the final vendor tree has `manifest.json` sha256 `b2ad6d14…28fa4`.
Its last vendor write was at 22:37:21Z (`follow_up.py`, `prior_section_unit_header.md`, the manifest). The recorded
default fork-test run (`forktest_default_port.txt`, about 5 min) ended at 22:44:26Z, so it ran on the final tree.
The vendor has not changed since then; later edits touched only lab-owned files (`test_vendor.py`, `harness/`).

## Deploy result (2026-11-18/19)

- Preflight just before the merge: 0 active `ingestion_task` rows, and 0 active `task` rows besides the idle
  `visual_graph_due` markers.
- Merge `3de45dbf8` (branch commit `fb747ce9b`). api, ingestor and admin were recreated back to back
  (`docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --force-recreate --no-deps api ingestor
  admin`), and `vendor_tool.py verify` passes on the merged tree.
- The api's fork pools logged `fork worker ready`, including `canonical-answer` (import 25.5 s). The ingestor and
  admin start their fork workers on first use, and none started: the ingestor only acked two redelivered
  duplicate enrichment rows.
- E-turns after the deploy (`e2e/after/summary.json` against `e2e/before/summary.json`, `api_turns.txt`):
  - All 6 turns end `outcome final` with `refusals []`, as before, so the gateway refuses no new shape.
  - Every TCM-chat turn still sends the grounding request with 7 page images (stub request 3), as before.
  - **E1 (loop)**, non-stream and stream:
    - before: one copy (the existing sentence dedupe), no notice;
    - after: one copy, then "The answer was stopped because it began repeating the same text; it may be
      incomplete."
    - The guarded attempt is engaged. On the non-stream turn, the answer call (stub request 4) now arrives with
      `stream: true`, where before it was `false`. Only RC-144's `_async_chat_guarded` (U2) sends a non-stream answer
      as a stream.
    - Not observable: whether the stop fired inside the attempt or only the answer-site trim acted. The stub writes
      all its pieces at once, so its byte count is the same either way, and the site trim alone also yields one copy
      plus the notice on an exact repeated tail. The in-attempt fire is pinned by the vendored
      `test_chat_model_rc144_stop.py`.
  - **E2 (plain):** the answer text is identical. After the deploy, citation markers `[ID:0] … [ID:4]` follow it,
    which the before-run lacked.
    - The cause is the evidence path, not the fallback code. The fallback condition
      (`multimodal_final_answer_active and prompt_chunks`) is byte-identical before and after.
    - Before, the stub's unusable grounding reply counted as a grounding failure, so the turn took the condensed
      text fallback and `multimodal_final_answer_active` was false. The answer call's system prompt carried 0
      `[Evidence` blocks.
    - After, the fork's W5 stage (slice S-B B2b-2a, `6165e7991`; `_aggregated_evidence`,
      `dialog_service.py:2802-2824`) feeds the ungrounded runs' stored-text fallback into Stage 2. The turn stays
      multimodal: 149 `[Evidence` blocks in the answer call's prompt, and the citation fallback appends markers
      (cap counted per unit since S-C C2, `4b969adc8`).
    - Both files are in the closure at `488e7379c`, so this is production's behaviour at that commit, not RC-144.
  - Not exercised live: the grounding success path (new grounding waves and evidence units with usable regions).
    The stub answers the grounding call with plain text, so only the grounding-failure path ran. A usable grounding
    reply needs a stub reply in the region-block format (cf. `harness/answer_stub.py`) or a real VLM turn (paid; an
    operator decision).
  - Not exercised after the deploy: ingest. No fork ingest, enrichment or index task ran on the new vendor.
  - **E3 (music, plain):** identical: "no relevant content" before the answer call, in both runs.
- Retrieval smoke through `:13000`: TCM, Psychology and music each answer code 0 with 30 chunks, and the top scores
  equal the S33 smoke (TCM 0.0107/0.0105/0.0103).
- `/api/v1/system/version` through `:13000` after the api recreate: 200. This closes the handover's open
  nginx-resolver check.
- Logs since the recreate: 0 `byte drift|traceback|panic` in api, ingestor and admin.
- Kept for re-runs:
  - the throwaway chat `966f337e…` (`rc144-e3-stub-throwaway`);
  - `tenant_model` `1cf6ecad…` at `model_type` 9 (`e2e/lab_data_change.txt`; revert by setting 1).
