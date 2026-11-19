# RC-211/218 (with RC-210/212) lab vendoring: review of the design and the diff (TIER regular)

Reviewer: FALLBACK — in-model review; codex unusable on both accounts: default `~/.codex` failed with "You hit your
spend cap set by the owner of your workspace"; work `~/.codex-work` failed with "Your access token could not be
refreshed". Model `gpt-6.1-sol`, read-only. Both runs exited 1 before any turn ran, so they could not have changed
the tree.

## Scope

- Captured patch: `/tmp/ragflow-go-review.patch`, 1527 lines, the working tree against `2bab606f5`. It covers:
  - the 8 vendored code files;
  - `manifest.json` and `test_vendor.py`;
  - `harness/q1e_prod_retrieval.py`, `test_q1e_prod.py` and `harness/q1e_driver.py`.
- Also reviewed: the 3 untracked pin files and `design.md`.
- `docs/develop/go_lab_rebase_prompt.md` (L71 amendment, new L76) changed during the review and is not in the
  captured patch. I read its current hunks, but only to check the claims they make.

## Impact checked

- **CodeGraph.** The worktree has no `.codegraph/`; the invoker should run `codegraph init /home/jo/rf/ragflow_go-rc211`.
  - I queried the main checkout's index (read-only) for `async_chat_streamly`, `rag_agent`, `_extract_visible_answer`
    and `LLMBundle`. Lab-owned code is byte-identical there, apart from this diff.
  - Lab-owned hits: only the fake bundles at `test_w2a_step0.py:382/910`.
  - CodeGraph misses the `canonical_answer.py` calls, which go through the `modules` object as
    `dialog_service.<attr>`. Grep closed that gap; grep supplements the graph here, it does not replace it.
- **Lab-owned code (vision_sidecar, outside vendor/, non-test) that uses the changed modules:**
  - `dialog_service.async_chat` (`canonical_answer.py:645`, `:679`) and `.rag_agent` (`:688`);
  - `._extract_visible_answer`, `.DialogService`, `.get_model_config_by_id`;
  - `llm_service.increase_usage_by_id` and `.model_instance` (q1e harness);
  - the `LLMBundle` chat-method wrappers (`w2a_step0.py:656-700`) and the `AsyncCompletions.create` wrapper (`:714-740`);
  - `chat_model.ProviderReplyError` (`canonical_enrich.py:89`);
  - `chat_model.OpenAI_APIChat` (`harness/chat_env_probe.py:14`, `harness/oracle_run.py:243`).
  - `stats.py`, `agent/component/*` and `provider_api_service.py` have no lab-owned users apart from the
    `test_vendor.py` pins.
- **API surface.** The vendored diff only adds `def`s and `class`es; none is removed or renamed.
  - An AST check of `LLMBundle` shows the method kinds and parameters unchanged. `async_chat` is a coroutine,
    `async_chat_streamly` and `_delta` are async generators, and `describe*` is sync.
  - The event keys `async_chat` yields are unchanged (`start_to_think`, `end_to_think`, `final`, `answer`).
  - `ProviderReplyError` is unchanged. The error text keeps the shape `f"{ERROR_PREFIX}: {error_code} - …"`, now
    produced by `_give_up_message`. This is the shape the w2a `ERROR_CODE` regex, `ANSWER.md` and `CANONICAL.md`
    rely on.
- **Literal sweep** over vision_sidecar (non-vendor), `internal/`, `docker/` and the living docs:
  - Line cites into the changed files: the only asserted ones are the 5 `VENDORED_ASSERTIONS` rows,
    `test_q1e_prod.py:282-285` and `q1e_driver.py:3643`. All moved.
  - Every other line cite is a comment, a synthetic fixture string or a history line, and none is compared with the
    vendor. That covers `test_w2a_step0.py:115-120`, `test_q1e3.py:603`, `test_q1e_prod.py:1788`,
    `w2a_step0.py:84/96`, `canonical_query.py:188`, the Go comments in `internal/` that cite upstream Python, and
    `go_migration_execution.md:196`.
  - Old sha256 of all 8 files: none appears outside `manifest.json` and the frozen October audit JSONs (`stats.py`
    and `message.py` only).
  - HEAD `manifest.json` sha256 (`67830214…`) and the file count `1362`: no hit outside audits.
  - Usage sites are recorded from the live stack (`q1e_prod_retrieval.py:515-530`), not checked against fixed lines.

## Answers

1. **Is everything exactly consistent? Yes.**
   - The 11 vendored files are byte-equal to `git show 1d2360ebc:<path>`.
   - Each manifest entry has commit `1d2360ebc`, sha256 and bytes that match. Only `files` changed: 1362 → 1365
     entries, 11 changed, 0 removed.
   - `PER_FILE_COMMITS` has 11 entries at `RC211_COMMIT` with matching digests, each once. The set equality at
     `test_vendor.py:306` covers them.
   - Line pins: the `llm_service.py` usage lines 260/266/349/368/416 hold exactly the asserted text. The only line
     added above them is `from contextlib import aclosing` (`:22`). The mutation test's insert at index 300 still sits
     between 266 and 349.
   - `python3 -B -m unittest test_q1e_prod.VendoredAssertionTests` passes (2 tests) in the worktree.
2. **Did the design miss a reference, closure file or doc? No code, pin, fixture or test closure was missed.**
   - Each of `4fba706e6`, `26fd52c1b` and `1d2360ebc` touches only the 8 files, the 3 pins, and non-vendored fork docs
     or `scripts/verify_vision_rebase.sh`.
   - The lab's HEAD bytes equal the fork parents: `26fd52c1b^` for the 7 files and `4fba706e6^` for `chat_model.py`.
     So no lab change is overwritten.
   - Every helper the pins import resolves in the vendor tree: `_load_provider_api_service`,
     `is_transient_provider_error`, `_stream_with_think_delta` (`dialog_service.py:4928`) and `common.llm_call_kind`.
   - Every fork `conftest.py` the lab vendors is identical at `1d2360ebc`.
   - The 3 pins are in `tests_required.txt`, and forktest collects 6, 28 and 35 of their tests.
   - Two doc-wording slips (Findings 2 and 3).
3. **Is the design's seam analysis correct? Yes, with one inaccurate sentence (Finding 1).**
   - Route lines `:645`, `:679` and `:688-690` are correct.
   - Before and after this change, the non-stream `rag_agent … break` leaves the generator to the finalizer's `aclose`,
     a drained task. An inner close error now goes up through the outer `aclose` in that same task, so the `unclean`
     verdict and the retire decision are unchanged.
   - `_close_stream` (`chat_model.py:207-229`) traces `Exception`s and does not raise them.
   - The cancel re-raise needs the running task's `cancelling()` to go up during the close. `drain()` never cancels
     the finalizer tasks. `unclean` skips cancelled tasks.
   - `cancelling()` needs Python 3.11 or later; the runtime is cpython 3.13.11.
   - `w2a_step0.py` (harness only, as the design says): its forwarder does not close the inner generator on an early
     close, because GeneratorExit is not an `Exception`. Its `create` wrapper returns the real SDK stream, so
     `_close_stream` finds `aclose`/`close`.
   - Stub harnesses: the `chat_stub.py` failures are HTTP 500 at request time. `answer_stub.py` answers misses with a
     `**ERROR**` text in an HTTP 200. Neither fails mid-stream, so RC-210's "retry only before visible output" does
     not change the fixtures they serve.

## Findings

**F1**
- UNIT: design §"Lab-owned code at the seam" item 2 (`design.md:53-54`), and the seam bullet of L76.
- VERDICT: FAIL (Low, wording).
- REASON: "Lab-owned code never cancels a task" is false for the harness. `harness/w2a_step0.py:951` runs
  `ca.run_turn` under `asyncio.wait_for(..., TURN_SECONDS)` (900 s, `:74`), which cancels the turn task. The runtime
  path has no lab cancel: `canonical_answer.py` and the worker contain no `cancel`, `wait_for` or `asyncio.timeout`.
- EVIDENCE: `w2a_step0.py:951-952`, `:74`.
- Consequence (SUSPECTED, inferred and not run): with the F1 re-raise, a cancel at the deadline that lands in
  litellm's shielded close ends a w2a turn with `TimeoutError`. Before, the swallowed cancel could let the turn
  finish late and be reported ok. That is harness only, w2a is closed, and the change is an improvement.
- SCOPE: wording in `design.md` and L76. Name `w2a_step0.py:951` as the one lab cancel source (harness). No code.

**F2**
- UNIT: L76 first bullet in `go_lab_rebase_prompt.md` ("the fork has no other change to them since `488e7379c`").
- VERDICT: FAIL (Low, wording).
- REASON: "them" is all 11 files. The pin `test_chat_model_rc210_stream_retry.py` was also changed by fork `16c045cda`
  (C11 reader pins, +17 lines), an ancestor of `1d2360ebc`, so those bytes are already vendored. The design's own fact
  covers only the 8 code files and is correct.
- EVIDENCE: `git -C /home/jo/rf/ragflow_p1 show --stat 16c045cda`; `git merge-base --is-ancestor 16c045cda 1d2360ebc`
  returns true.
- SCOPE: L76 wording. Either say "the 8 code files" or name `16c045cda` for the pin file.

**F3**
- UNIT: `design.md:69-73` (the Edits bullet).
- VERDICT: FAIL (Low, wording).
- REASON:
  - The design says "31 there now, 3 moved on". In fact 30 of the 34 files `fb747ce9b` pinned at `RC144_COMMIT`
    remain: `vision_pipeline.py` moved to `3aad236e8` (RC-224) as well as the 3 moved here. The amended L71 text lists
    all four correctly.
  - `design.md:71` also leaves the fragment "(14 → … entries at `RC211_COMMIT`: 11)" unfinished.
- EVIDENCE: the set of `RC144_COMMIT` entries in `git show fb747ce9b:vision_sidecar/test_vendor.py` (34), intersected
  with the current file, gives 30. The moved files are `dialog_service.py`, `llm_service.py`, `vision_pipeline.py`
  and `chat_model.py`.
- SCOPE: `design.md` wording only.

No Medium or higher findings.

Outside scope, not a finding: `w2a_step0.py:87` `GAP_MESSAGES` matches "Grounding gaps (ungrounded batches
dropped)". That text is absent from the vendored `dialog_service.py` both at HEAD (0 hits) and after this change, so
it predates this unit. It is stale only in the closed w2a measurement and is not a production bug.

## Tests touched

- `vision_sidecar/test_vendor.py`: `PER_FILE_COMMITS` adds 8 and moves 3. The invoker's host run passed; I did not
  re-run it.
- `vision_sidecar/test_q1e_prod.py`: the pins moved. I re-ran `VendoredAssertionTests` and both tests passed.
- The three vendored pin files (69 tests) belong to the forktest, which is still running. I have not judged them.

## Verdict

SHIP WITH FIXES. All three fixes are wording in `design.md` and in L76. The code, manifest and pins need no change.
