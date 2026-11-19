# RC-211/218 vendoring: seam review (TurnTasks / drain)

Reviewer: FALLBACK (in-model review). Codex gpt-6-astra could not run on either account: default profile hit the workspace spend cap ("You hit your spend cap set by the owner of your workspace"); work profile (~/.codex-work) failed with "Your access token could not be refreshed. Please log out and sign in again."

Scope: `git diff -- vision_sidecar/vendor/` in /home/jo/rf/ragflow_go-rc211 (1274 patch lines, 8 files), judged only against the lab consumer `vision_sidecar/canonical_answer.py`, which is byte-identical to the main checkout.

## Impact checked

- CodeGraph not initialized in /home/jo/rf/ragflow_go-rc211. canonical_answer.py symbols were taken from the /home/jo/rf/ragflow_go index, where the file is byte-identical. The vendor symbols there are the PRE-change versions, so the vendor impact below is a GAP covered by reading the code: the new `_owned_stream`/`_committing`/`aclosing` call sites have no CodeGraph caller check.
- `TurnTasks`: one caller, `AnswerWorker.handle` canonical_answer.py:366. `TurnTasks.unclean`: one caller, handle :409. Python `drain`: one caller, handle :408.
- `_close_stream` (pre-change index): callers `Base._async_chat_streamly` and `_async_chat_guarded`. In the worktree, read directly: chat_model.py:207-228, the finally at :716, `_owned_stream` :232-240, and through `_owned_stream` the Base tool rounds and fallback round, `GoogleChat._async_chat_streamly`, `LiteLLMBase._retrying_chat_streamly` and the LiteLLMBase tool rounds.
- `LLMBundle.async_chat_streamly_delta` (pre-change index): callers `async_chat_solo`, `async_ask`, and the `async_chat` final stream, which is the lab stream path at dialog_service.py:4202-4226.
- Diff files not on the lab answer path, by import grep (literal; no CodeGraph in the worktree):
  - `agent/component/{agent_with_tools,llm,message}.py`: canonical_answer.py, dialog_service.py, agentic_rag.py and harness/* contain no `agent.component` / `from agent` import.
  - `provider_api_service.py`: the hunk is `verify_api_key` (API-key check), which nothing on the answer path imports. Its only mention under vendor/api/db, vendor/rag and canonical_answer.py is a comment in rag/llm/model_meta.py:52.
  - Neither file was reviewed further.
- Provider stream close behaviour in the lab api image (Python 3.13.11):
  - openai 2.29.0 `AsyncStream` has `close` and no `aclose`, so its `_close_stream` behaviour is unchanged.
  - litellm `CustomStreamWrapper.aclose` runs under `anyio.CancelScope(shield=True)`, catches BaseException, and creates no task.

## Where the change can reach `unclean`/`drain` at all

`drain` and `unclean` run only when `retire` is False after the turn task (canonical_answer.py:403-409). Every way the turn task ends with an exception other than SetupAnswer, a bare BaseError or a pre-try Exception already sets retire True and skips the drain:
- TurnError in the generate phase: retire True (:377).
- GatewayRefused: retire True (:392).
- Any other BaseException, CancelledError included: kind "boundary", retire True (:395-397).
So the change can alter a drained outcome only on turns that end "final" (or "error" in setup), through tasks still pending or created after the turn returned.

## Sequences analysed

S1. Stream turn that completes normally (async_chat, canonical_answer.py:679). Every new in-band close runs on a generator that is already exhausted, so `aclose()` does nothing:
- `_stream_with_think_delta` finally (dialog_service.py:4928-4940) -> `_KindScopedStream.aclose` -> the exhausted LLMBundle generator.
- `_think_delta_events` has no early `break` and always exhausts `stream_iter`.
- The `aclosing` layers in LLMBundle (llm_service.py:697), stats (:429, :443) and Base/LiteLLMBase.
The one close that now does real work in the turn task is `_close_stream` on a litellm stream, which used to be a no-op because the wrapper has only `aclose`. Its errors are swallowed by litellm (BaseException) and by `_close_stream` (Exception). Outcome: unchanged, "final" with retire False; the only cost is the latency of one connection release.

S2. Mid-turn early stops inside the fork, all in-band in the turn task. Pre-change, the abandoned inner generator got a finalizer aclose task during the turn, and that task ended cleanly. Now the inner generator is closed in-band. In each case GeneratorExit lands at a point followed only by `return`, or inside an `_owned_stream`, whose `_close_stream` raises nothing but a grown cancel:
- LLMBundle's int-sentinel `break` (llm_service.py:699-700, and the same in `_delta`).
- The model-side sentinel and error yields:
  - Base: chat_model.py:744-753.
  - The Base tool loop: :1143, :1178, :1212, :1220.
  - `LiteLLMBase._retrying_chat_streamly`: `yield total_tokens; return`, or `yield e; yield total_tokens; return`, after its `_owned_stream` block.
  - `GoogleChat._async_chat_streamly`: an `aclosing` super-stream or an `_owned_stream`.
- `_committing` wrappers: `aclosing` only.
No layer catches GeneratorExit: every `except Exception` excludes it, and the LLMBundle `except BaseException` calls `_end_generation_on_error` (which swallows its own errors, llm_service.py:98-112) and re-raises. The qwq branch of `_async_chat` (chat_model.py:1228-1245) and `_async_chat_guarded` (:1274-1320, openai only, unchanged close) are untouched or exhaust their stream. Outcome: unchanged, one task fewer in `TurnTasks.tasks`. That task was not judged before either, because it ended clean.

S3. Stream turn aborted by the lab: `out()` raises inside the loop at canonical_answer.py:679-682. An Exception becomes TurnError("generate"), retire True (:377). A BaseException gives retire True (:397). There is no drain and no `unclean`; the process exits with `os._exit(0)`. The order of inner closes is irrelevant. Unchanged.

S4. Non-stream `rag_agent(...): break` (canonical_answer.py:688-690), the only lab route where a finalizer close of fork generators is drained and judged. What is suspended at the break:
- `rag_agent` (unchanged by the diff) is at one of these yields:
  - the `async for ans in async_chat(...)` delegations (dialog_service.py:5380, :5391, :5407);
  - the non-stream agentic branch `yield res` (:5709), after an awaited non-stream `chat_mdl.async_chat`.
- In non-stream mode `async_chat` reaches its first yield only through `_finished_answer_events` (:4134-4155, single `yield res`), the empty/overflow yields (:2244, :3564), or `async_chat_solo`'s non-stream branch (:574-592). All of these await non-stream `async_chat` calls before yielding. The deep-research loop yields only `if stream`.
- So when the lab breaks, none of the generators the diff changed is alive (`_stream_with_think_delta`, LLMBundle stream methods, CountingChatModel, model streams). The finalizer aclose task closes `rag_agent`, `async_chat` and `_finished_answer_events`/`async_chat_solo`, which the diff does not touch.
Outcome: unchanged.

S5. CancelledError re-raise in `_close_stream` (chat_model.py:220-228).
- If it reached the turn task, it would end "boundary" with retire True (:395-397). It would not be skipped, because `unclean` skips cancelled tasks only for siblings (:964).
- Cancel sources:
  - Lab code: canonical_answer.py has no `.cancel()`, `wait_for` or `asyncio.timeout`, and `drain` uses `gather(return_exceptions=True)`.
  - Fork, on the answer path (sweep below): `drive.cancel()` (dialog_service.py:5679) is in the `rag_agent` stream=True branch. The lab never takes it: stream=False at :688, and `async_chat` never calls `rag_agent`.
  - `asyncio.timeout` blocks on the agentic path: agentic_rag_graph.py:170 `_bounded`, and harness/action_session.py:1206, :1473, :1700, :1876, :2063.
  - `asyncio.wait_for` in rag/llm/tool_decorator.py:326 and common/mcp_tool_call_conn.py.
- When one of those timeouts expires during a litellm close, pre-change there was no close (no `close` attribute), so the cancel landed at the next await inside the block. `asyncio.timeout` turned it into TimeoutError, which `_bounded` handles. Post-change litellm's shielded close swallows the cancel, `_close_stream` sees `cancelling()` grow, and re-raises inside the same block, so the same TimeoutError follows. A cancel delivered before the close starts is already counted in `cancels_before`, so it is never raised twice.
- Sweep limits: literal grep of rag/advanced_rag, rag/llm, common, rag/nlp, rag/prompts, dialog_service.py, llm_service.py and canonical_answer.py for `.cancel()`, `wait_for(`, `asyncio.timeout(`, `TaskGroup(`, `CancelScope(`, `move_on_after` and `fail_after`. knowlege_compile hits are ingestion-side. Decorator-based timeouts outside these directories were not swept.
- Outcome: the re-raise restores the pre-change cancel outcome. No new boundary/retire path in the lab.

S6. Drain hang. `drain` loops while tasks are pending (canonical_answer.py:979-985). The change adds no task source: litellm's shield is an anyio scope, not `asyncio.shield`. On the only drained route (S4), no changed generator is alive, so no new close runs in the drain. In-band litellm closes (S1/S2) run in the turn task before the `draining` frame. A blocked close there would delay the turn under the Go silence bound, not the drain. It is a local httpx response close: SUSPECTED negligible, not measured.

## Findings

UNIT: TurnTasks.unclean retire decision / terminal kind
VERDICT: PASS (no change)
REASON: S1-S5. Only "final" or setup-error turns are drained (canonical_answer.py:403). On the one drained fork route (S4), no generator touched by the diff is alive at the break. In-band closes in the turn task are no-ops, end at a GeneratorExit followed only by `return`, or swallow their errors.
EVIDENCE: canonical_answer.py:377, 392, 395-411, 688-690, 955-971; dialog_service.py:5380-5409, 5693-5709, 4134-4155, 574-592; llm_service.py:697-716, 98-112; chat_model.py:207-240, 716, 744-753, 1143-1220
SCOPE: none

UNIT: drain termination
VERDICT: PASS (no change)
REASON: S6. No new task source and no changed generator alive on the drained route.
EVIDENCE: canonical_answer.py:974-985; litellm CustomStreamWrapper.aclose (lab api image)
SCOPE: none

UNIT: CancelledError re-raise in _close_stream
VERDICT: PASS (no change in outcome)
REASON: S5. No lab cancel. The only fork cancel sources reachable are `asyncio.timeout`/`wait_for` blocks, where the re-raise reproduces the pre-change TimeoutError. A CancelledError in the turn task would be "boundary"/retire, but nothing in the lab produces one.
EVIDENCE: chat_model.py:220-228; agentic_rag_graph.py:168-173; dialog_service.py:5583, 5679; canonical_answer.py:395-397, 688
SCOPE: none. Sweep limits are stated in S5.

UNIT: a19b pin coverage of the vendored close chain
VERDICT: GAP (Low, not a defect)
REASON: `test_a19b_*` run against a scripted dialog_service. Its `rag_agent`/`async_chat` are plain generators that never enter the vendored LLMBundle/Base/aclosing chain, so they pin TurnTasks/drain semantics but not this diff's effect on them. The conclusions above rest on reading the code.
EVIDENCE: test_canonical_answer.py:1355-1365 (fake rag_agent), :1843-1845 (aclose_raises pin)
SCOPE: optional pin driving the real vendor generators through AnswerWorker.handle

## Verdict

SHIP. For the lab worker, moving the inner closes in-band and adding the CancelledError re-raise changes no TurnTasks.unclean/drain outcome: retire decisions and terminal kinds are unchanged, drain gets no new way to hang, and no new exception reaches the turn task.
