# RC-211/218 (with RC-210/212) lab vendoring — design, 2026-11-19

Register RC-211 "Lab follow-up": vendor from fork `1d2360ebc` (prod invariant 245, deployed 2026-11-19; code
`26fd52c1b` + astra F1 `1d2360ebc`). Branch `lab/rc211-vendor`, worktree `/home/jo/rf/ragflow_go-rc211` (the main
checkout's `vision_sidecar` is bind-mounted live).

## Hard facts

- Fork commits touching the 8 code files since what the lab vendors: `4fba706e6` (RC-210/212, invariant 243;
  `chat_model.py` only), `26fd52c1b` and `1d2360ebc` (RC-211/218, invariant 245). Nothing else
  (`git log 488e7379c..1d2360ebc` and `22bb64331..1d2360ebc` per file). So vendoring `chat_model.py` at `1d2360ebc`
  also brings RC-210/212; this unit closes the lab side of RC-210, RC-211, RC-212 and RC-218 together.
- Lab state before: `chat_model.py`, `llm_service.py`, `dialog_service.py` at `488e7379c` (RC-144, L71);
  `stats.py`, `agent/component/{llm,agent_with_tools,message}.py`, `provider_api_service.py` at base `22bb64331`.
  None of the 8 is a recorded lab change.
- `vendor_tool.py update --commit 1d2360ebc` with the 8 code files and the 3 pin files
  (`test_chat_model_rc211_stream_close.py` 35, `test_stream_close_rc211.py` 6, `test_chat_model_rc210_stream_retry.py`
  28): updated 8, new 3, closure introduced 0, resolved 0, residue unchanged (`update_1d2360ebc.json`).
- Static-invisible closure (L71 checks): fork `git diff --name-only 488e7379c 1d2360ebc -- test/ rag/prompts/` adds
  only the 3 pin files (plus RC-224's, already vendored). Their helper imports are vendored and unchanged in the range:
  `test/unit_test/api/apps/services/test_provider_api_service.py` (base), `rag/graphrag/general/extractor.py` (base),
  `common/llm_call_kind.py` (`488e7379c`).
- Gate literals: the lab has no `verify_vision_rebase.sh`. `git grep "_committing(\|committed="` outside the vendor
  finds nothing relevant. The lab equivalent of prod's invariant 243/245 gate is `test_vendor.py` `PER_FILE_COMMITS`
  (bytes pinned by digest) plus the vendored pin files run by forktest.
- Old digests of the 8 files: referenced only by `test_vendor.py` (3 entries) and by frozen October audit JSONs
  (`vision_copy_20261002`, `canonical_resolution_20261002`), which are historical records and stay.
- Line pins: `llm_service.py` gains one import line (`from contextlib import aclosing`) above every usage line, so
  `harness/q1e_prod_retrieval.py` `VENDORED_ASSERTIONS` lines 259/265/348/367/415 become 260/266/349/368/416;
  `test_q1e_prod.py:282-285` (asserts 348/367 reported, 259/265 not) and the reason string at `q1e_driver.py:3643`
  move with them. Other line cites (`test_w2a_step0.py:115-120` dialog_service frames, `test_q1e3.py:603`,
  `test_q1e_prod.py:1788`, comments in `w2a_step0.py:84/96`, `canonical_query.py:188`) are synthetic fixture strings
  or comments, already not equal to current vendor lines before this change, and not asserted against the vendor:
  untouched.
- Authority: L1 asks for an operator decision per re-copied fork commit. Precedent: RC-224 (`3aad236e8`) was vendored
  under the standing operator rule of 2026-10-12 ("whenever you stumble across bugs in prod code, fix and document")
  and the handover's queued unit; this unit follows the same route and records it in L76.

## Lab-owned code at the seam (the RC-211 class in lab code)

- `canonical_answer.py` route copy (chat_api route): consumes `dialog_service.async_chat` / `rag_agent`
  (`:645`, `:679`, `:688`). Non-stream `rag_agent … break` (`:688-690`) leaves the generator to the loop's
  finalizer `aclose` task; `drain()` awaits it and `TurnTasks.unclean` judges it (pins `test_a19b_*`). This is a
  byte copy of the fork route, which RC-211 did not change (`chat_api.py` not in the commit; fork design v2's
  uncovered list). Unchanged here.
- What changes underneath: inside the turn, the vendored forwarding layers now close their inner streams within
  the outer `aclose()` instead of in later finalizer tasks. Effects on the lab seam:
  1. fewer finalizer tasks reach `drain()`; a close-time error that used to end a drained finalizer task (→
     `unclean` → retire) now surfaces in the task that runs the outer `aclose()` — for the route's `break` that is
     still the finalizer task, so the retire decision is unchanged; `_close_stream` traces close errors without
     raising (pin `test_p7_a_failed_close_is_traced_not_raised`);
  2. `_close_stream` re-raises a `CancelledError` swallowed by litellm's shielded close (F1); `unclean` treats
     `CancelledError` as clean. The runtime path never cancels a task (`canonical_answer.py` has no `cancel`; the
     silence bound is enforced from Go). The w2a harness does (`w2a_step0.py:951` `wait_for(…, TURN_SECONDS)`): there a
     turn past its deadline may now end in `TimeoutError` instead of finishing late (sol F1; harness only). Cancels inside the turn come from fork code (timeouts, grounding waves),
     whose close behaviour is the fork's pinned behaviour — question for the astra pass: can a re-raised cancel now
     end a task that `unclean` previously judged differently.
- `harness/w2a_step0.py` wraps `LLMBundle` chat methods with a plain `async for … yield` forwarder (harness-only,
  step-0 measurement, not a runtime path): the RC-211 late-finalize class in harness code. The wrapped methods stay
  async generator functions (`inspect.isasyncgenfunction` path unchanged). Recorded, not changed (not runtime;
  w2a is a closed measurement).
- No lab code substitutes model objects or async generator fakes into the vendored chat stream path
  (`canonical_bootstrap.py`, `canonical.py`: no `async_chat_streamly`/`aclose` hits), so every stream the vendored
  `aclosing` wraps has `aclose`.

## Unit

- Input: fork `1d2360ebc` blobs via `vendor_tool update` (done in the worktree).
- Edits (lab-owned files only):
  - `test_vendor.py`: `RC211_COMMIT = 1d2360ebc…`; `PER_FILE_COMMITS` moves `chat_model.py`, `llm_service.py`,
    `dialog_service.py` from `RC144_COMMIT`, adds `stats.py`, the three agent components, `provider_api_service.py`
    and the 3 pin files (11 entries at `RC211_COMMIT`).
  - Line pins as above (3 files).
  - Docs: L76 in `go_lab_rebase_prompt.md` (and L71's "34 files at `488e7379c`" amended: 30 there now; `vision_pipeline.py` moved to `3aad236e8` by RC-224, 3 moved on here);
    register lab status for RC-210, RC-211, RC-212, RC-218; ledger entry; handover.
- Output: merged branch, services recreated.
- Failure state: any gate failing → no merge (or the merge reverted and api/ingestor/admin recreated on the previous
  tree).

## Gates

1. `vendor_tool.py verify` and `provenance --source ragflow_p1` (11 files at `1d2360ebc`).
2. Host pytest `test_canonical.py test_vendor.py`; lab-image `test_vendor`.
3. forktest on `tests_required` (192 files) minus 10 that fail collection without services (`api.apps` config):
   before (main checkout, minus the 3 new pin files) vs after (worktree). Expect after = before + 69 passed (35 + 6 +
   28) with an identical failure set; any other delta explained. The 10 run with `--lab-services`, before and after.
4. Full sidecar lab-runtime suite (`run_sidecar_wt.sh`), compared with the RC-144 run's per-module results.
5. pyright (lab config).
6. Reviews: sol on this design + the diff (TIER regular); one narrow astra pass on the lab-seam question (TurnTasks /
   drain retire outcomes, cancel re-raise vs the silence bound).
7. Deploy: preflight (0 running ingestion tasks, idle `task` rows), merge, recreate api/ingestor/admin at once,
   in-container verify + manifest sha, retrieval smoke 3/3, `e2e_rc144.py` re-run (stub, free; the guard stop now goes
   through `_close_stream`), raw log scan for `byte drift|traceback|panic`.
