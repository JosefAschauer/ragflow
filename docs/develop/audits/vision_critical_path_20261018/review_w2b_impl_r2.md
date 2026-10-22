# W2b impl review round 2 (final) — fix diff 2ef8c899b..HEAD (24194a8d8, e2fac34c0)

## Impact checked
- TurnTasks (codegraph callers, worktree): only AnswerWorker.handle (canonical_answer.py:351) instantiates it.
- drain (codegraph callers): only AnswerWorker.handle (:387) (other "drain" hits are unrelated vendor test helpers).
- run_turn (codegraph callers): handle (:352, now via loop.create_task), run_turn_sync (:642, unchanged, no TurnTasks/drain); codegraph MISSES harness/w2a_step0.py:950 (`ca.run_turn` module-attribute call, under asyncio.wait_for, no TurnTasks/drain — unchanged by this round). Found by literal grep.
- AnswerWorker.handle: only main (:898, one loop per worker process). Not called by the harness.
- Vendored task creators reachable in a turn (grep, literals): dialog_service.py:1515 create_task(research), :2746 asyncio.gather of _bounded_ground coroutines (inside try/except Exception -> single-call fallback, :2780), :5155 create_task(_drive_stream); agentic_rag_graph.py:619 gather(return_exceptions=True); chat_model.py tool-call gathers. All go through loop.create_task -> recorded by TurnTasks.

Reviewer: codex gpt-6.1-sol (profile: default) — Codex found no runtime defect; finding #1 below is in-model (Codex missed it), probe-reproduced. Codex output: scratchpad/codex_r2.out.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (regression; mechanism VERIFIED, vendored trigger SUSPECTED) | canonical_answer.py:827-837 (TurnTasks.unclean), :386-388 | unclean() judges every recorded task, including child tasks whose exception the route itself awaited and handled, so a clean `final` (or a setup error raised through a gathered child) retires the worker. Design §4.4 and the old drain judged only tasks left pending ("a drained task"). | Narrow: retire on a recorded finished task only when its exception is a BaseException that is not an Exception (SideEffectDenied, GatewayRefused, i.e. a boundary crossed), plus any exception in a task still pending at drain start; or document the wider rule in §4.4 as intended (churn cost) and pin a handled-gather cell. | VERIFIED (host probe: gather(bad(), sleep(0)) inside try/except Exception in the turn -> turn returns 'final', unclean() True). Reachable: dialog_service.py:2746 gather of _bounded_ground inside `except Exception` fallback (:2780), when _async_multimodal_chat raises rather than returning **ERROR**; rag_agent tool gathers. Cost: worker exit + respawn on a correct answer; no wrong answer. |
| 2 | Low (test sensitivity, regression in pin d) | test_canonical_answer.py:1012-1016, :1360-1362 | Pin (d) kills the single-pass mutant only when the sibling_chain turn finishes in < 1.0 s (else the child is spawned during the turn and the first pass sees it) and the q2 report turn reads STATE in < 2.0 s; both requests use the same TOKEN. | Use an event/step-count handshake instead of wall-clock, or give q2 a different token. | VERIFIED by reading; cannot flake for the correct implementation (drain always awaits), only lose mutant sensitivity under load. |
| 3 | Low (unreachable today) | canonical_answer.py:801-837 | Tasks created before TurnTasks.__enter__ and still pending are awaited by drain (all_tasks) but never judged; the old drain judged them. | None needed now; note in §4.4. | VERIFIED no reachable source: main creates the loop just before the frame loop (:893), each handle drains to empty, and a between-turn GC finalizer's create_task runs via call_soon inside the next turn's factory (recorded there, but then judged in and bound to the next turn — pre-existing, mitigated by gc.collect in drain). |

Finding #1 reachability check: _ground_one_batch turns provider errors into `**ERROR**` strings and _async_multimodal_chat (vision_pipeline.py:5790-5829) returns a timeout string; it still raises on a non-own TimeoutError, on convert_last_user_msg_to_multimodal, or on a model wrapper that raises; chat_model tool gathers catch inside _exec_tool. So the trigger is possible (the :2780 fallback exists for it) but not routine -> Low. Framing: ANSWER.md in this diff already states the wider rule ("whenever it ended"); only w2b_design.md §4.4 ("a drained task") is stale. The widening is what r1 #1 prescribed, not implementer drift. Recommended (smaller) remedy: update §4.4 to the wider rule and add a handled-gather pin (retire:true expected) so the cost is a recorded decision. Alternative narrowing (judge finished tasks only for BaseException-not-Exception) re-opens part of r1's gap: a fire-and-forget sibling raising an ordinary Exception at once would pass again, and the r1 pins (SideEffectDenied) would not catch that.

## Verified clean
- Task creation coverage: asyncio.ensure_future(coro), gather of bare coroutines (ensure_future), TaskGroup, run_coroutine_threadsafe and call_soon_threadsafe(loop.create_task, ...) all reach loop.create_task and so the factory when they execute on the loop during the turn; the async-gen finalizer hook schedules call_soon_threadsafe(self.create_task, agen.aclose()) -> recorded. Not recorded: a direct asyncio.Task(...) construction (none in vendor outside tests) and tasks on other loops (not drained either; pre-existing).
- drain helpers: run_until_complete(asyncio.sleep(0)) creates a recorded task that ends clean; gather(*pending) over existing Tasks returns a _GatheringFuture, no new Task. Neither can set unclean.
- Clean pending aclose on a non-stream success: awaited by drain before unclean(); unclean skips not-done and cancelled tasks. No false retire.
- Restore: __exit__ restores the prior factory on every exit, including KeyboardInterrupt/SystemExit re-raised from handle; host probe shows get_task_factory() None after the block. A prior factory is chained (main sets none).
- Exit order: `with binding, TurnTasks(loop)` exits TurnTasks first, then the binding; drain and unclean run inside both, so drained tasks run bound to this turn.
- Factory **kwargs passthrough (name=/context= on 3.13): evidenced by the implementer's lab-runtime run (Ran 88 OK), not by this review.
- Except order in handle: GatewayRefused and SideEffectDenied are BaseException (canonical_query.py:53, canonical.py:35), so the pre-existing `except Exception` setup branch does not swallow them.
- Harness w2a_step0.py:956-959: SetupAnswer branch before the generic one; record shape phase=setup.
- ANSWER.md frame_write narrowing matches main's ready/fatal path (:887, :904).

## Tests touched
- New/changed pins: (a) pre_try, (b) boundary replacement retire True (host), (c) broken stream stream=False subTest, (d) sibling_chain, (f) invalid start fatal, #1 sibling_fast and aclose_raises, #4 harness source pin (AST string: proves structure, not execution).
- Not executed by this review: the process pins skip on the host; mutant kills for (a), (c), (d), (f) and both #1 pins are the implementer's lab-runtime claim. Host run by invoker: 196 OK (47 skipped).

## Remaining risk
1. Handled child-task exception retires a correct turn (finding #1) - regression from this branch (fix round), cost = worker exit + respawn after a correct terminal frame; never a wrong answer or a stuck worker.
2. Pin (d) mutation sensitivity depends on wall clock (finding #2) - regression in the new pin; no flake for correct code.
3. Pre-entry pending tasks not judged (finding #3) - unreachable today.
4. Between-turn GC finalization runs in the next turn's binding - pre-existing, mitigated by gc.collect() in drain.
5. Harness run_turn path has no drain/retire - pre-existing, harness-only.

## Verdict
merge-with-recorded-gaps (record #1 in §4.4 with a handled-gather pin, or narrow per the caveat; #2 optional).
