# Review w2b_design.md r2 (TIER complex, round 2 of 2)
Reviewer: codex gpt-6-astra (profile: default) + reviewer verification and own probes.
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/e0b78cea-efe2-4333-b2c4-9e6c629b39d3/scratchpad/codex_w2b_r2_e0b78cea.out (exit 0, tree unchanged)

## Impact checked
- codegraph callers run_turn -> run_turn_sync only (canonical_answer.py:539); AnswerWorker -> no indexed callers (harness via grep, design §0).
- codegraph callers boundary_code -> canonical_admit.judge, canonical_validate.handle, canonical_query.Worker.handle (unchanged in W2b; answer_boundary is new).
- codegraph callers rag_agent (dialog_service.py:4953) -> session_completion (chat_api.py:1600) + vendored tests; run_turn calls it (non-stream) by attribute, missed by CodeGraph (callback-style).
- thread_pool_exec (misc_utils.py:245): `with ThreadPoolExecutor` -> shutdown(wait=True) joins on any unwind; threads outlive a turn only while the awaiting coroutine is pending.
- Fire-and-forget threads in reachable fork paths: llm_service.py:529/557/580 daemon threads; grep callers only rag/app/resume.py (ingestion), not the answer path.
- create_task in the answer path: dialog_service.py:1515 (awaited), :5155 drive (cancelled in rag_agent's finally only when the generator is closed).
- Go: decodeResult/CheckResult internal/forkquery/route/frame.go:45-55 (R1 only).

## Findings
1. High VERIFIED (regression): §4.4 "pending task after final -> retire" retires EVERY non-stream success turn. run_turn non-stream `break`s out of `rag_agent` (canonical_answer.py:530-532); the abandoned async generator is finalized by the loop's asyncgen hook, which schedules an `aclose()` task that is still pending when run_until_complete returns. Probe with the lab Python 3.13.11 (docker exec ragflow-go-app-api-1 /lab-python/bin/python): pending after run_until_complete = 1 (`async_generator_athrow`); nested generators (rag_agent -> async_chat) cascade: still 1 pending after the NEXT run_until_complete. Contradicts "start-up cost lands only on failed turns"; the tempting fix (ignore athrow tasks) reopens r1 #1 (rag_agent's finally does drive.cancel(); in the reasoning path the drive task keeps running the agentic LLM loop after the break). Explicit `await agen.aclose()` after the break is NOT enough: second probe (lab 3.13) shows the nested async_chat athrow still pending after the outer aclose; a drain loop (asyncio.wait on all non-current tasks, repeated until none) clears it. Do not use loop.shutdown_asyncgens() (teardown-only, marks the loop). Fix: after the turn, still bound, drain finalization tasks, then apply the residue check; the drain is not worker-bounded (an unwind through thread_pool_exec blocks in ThreadPoolExecutor.__exit__), so the parent's deadline/kill is the bound; refused / error generate retire without draining. Pin A3 must assert the worker answers the next frame.
2. Medium VERIFIED (code reading: thread_pool_exec's executor + concurrent.futures atexit join; Codex subprocess probe showed a retiring worker staying alive) (regression, Codex #1): retirement via the query-style return/SystemExit waits for executor threads (thread_pool_exec's ThreadPoolExecutor threads are joined at interpreter exit); a retired worker with a sibling in a gateway call stays alive. Use os._exit(0) after the terminal frame write + stderr line; A19b cell with a blocked executor sibling.
3. Medium VERIFIED-by-design-text (regression): retirement has no in-band signal. Terminal frame then exit 0 is indistinguishable, at dispatch time, from a healthy worker; Go's pool may write the next `answer` frame before it observes EOF/exit, and that request then fails as "EOF mid-request". Add `"retire": true` (or a `retired` frame) to the terminal frame so W2d never dispatches to it; exit status 0 then only confirms.
4. Medium VERIFIED (regression, Codex #2): A18 "worker stays" contradicts §4.4 (event encode failure is a boundary after binding -> retire; the async_chat generator is also left suspended). §4.4 bullet "no request content ends the worker" likewise. Make A18 expect the boundary at the event's seq, then retirement.
5. Low VERIFIED (regression): §4.4 "boundary raised after the turn was bound" vs "pre-binding request boundaries keep the worker" is ambiguous for run_turn's own pre-try BoundaryErrors (pass_all_history, no_store_history, chat_model_override; canonical_answer.py:424-439), raised after `bound.__enter__` but before any await. As written they retire. Define the rule on observed residue (finding 1's drain) or state these keep the worker.
6. Low VERIFIED (underspecified): SetupAnswer raised at canonical_answer.py:443-444 is inside `try ... except Exception -> TurnError("setup", error, None)` (:469-470). If SetupAnswer subclasses Exception, handle receives TurnError wrapping it and must unwrap, else error_body gives code 100 repr. State the type (BaseException-free Exception unwrapped by handle, or raised outside the try). A8 catches it either way.
7. Low VERIFIED (pre-existing pin weakness, Codex #3): A14 "no reset" mutant survives: take() empties the records (canonical_answer.py:208-210), so a fallback turn then a healthy turn yields [] without reset. Seed an untaken record (e.g. a boundary turn, which takes nothing) before the second request.
8. Low VERIFIED (regression, Codex #4): §9 rows 9-16 cite the wrong r1 numbers; actual mapping 9->14, 10->9, 11->10, 12->16, 13->15, 14->13, 15->11, 16->12. Content of every r1 finding is addressed.

## r1 closure (content-wise)
1 partially (findings 1-4 above); 2 closed (decoder accepts absent; restart-then-merge order); 3 closed (D14 unamended, R1); 4 closed; 5 closed (finding 6 detail); 6 closed (no float coercion in merge_generation_config, _generation_params.py:43-48, Decimal survives -> type assert bites); 7 closed (A12a); 8 closed; 9 closed; 10 (r1 #10) closed; 11 (A15) closed by move to R1; 12, 13, 14(seq), 15, 16 closed.
9. Low VERIFIED (underspecified): §4.3 specifies write failure only inside emit. The terminal frame's write failing in handle, and a mid-frame failure after a partial write (write_frame loops, canonical_query.py:117-121), are unspecified; correct behaviour is exit 1 without a fatal attempt on a truncated stream (query main attempts a fatal write after any BaseException, which would append to a truncated frame). State it.

## Remaining risk
- Regression (new §4.4 rule): findings 1-5 and 9; all design-level edits to one rule plus pins A3/A18/A19b.
- Regression (doc): finding 8.
- Underspecified, unexecuted: SetupAnswer dispatch (6), write-failure paths (9); no answer transport exists yet.
- Pre-existing: A14 reset mutant (7).

## Verdict
ACCEPT WITH CHANGES (round 2 of 2, no round 3). Fold 1-4 into §4.4/§6 before implementation; 5-9 small. Operator decides.
