# Review: ac9b155b5 (lab/grounding-timeout) — implementation r1 (in progress)

## Own verification so far (Claude, pending Codex gpt-6-astra)
- Callers of _async_multimodal_chat: exactly dialog_service.py:2535 (_ground_one_batch) and :2704 (single) + tests (codegraph callers). Both pass timeout_seconds.
- Test fakes monkeypatching _async_multimodal_chat (final_answer.py:789, :886) take **_kwargs -> no TypeError.
- vendor_stack/call_site through asyncio.wait_for on lab 3.13.11: frames batch->mm->wait_for->inner stay on one chain (checked in lab image) -> G1/G2 classification unchanged.
- Production Python 3.13.11 (ragflow_test) -> `except TimeoutError` catches wait_for expiry in prod too.
- Production patch: the 5 fork-file hunks git-apply --check cleanly on current ragflow_p1 copies (chat_model offset 119); prod chat_api/dialog_service/chat_model digests already differ from fork_sha256 (later deployed fixes) -> apply as hunks, never whole files. 4 test files identical to fork_sha256.
- Manifest: all 9 RC-24 entries' sha256/bytes match the worktree files; fork_sha256 == test_vendor LAB_CHANGES.
- Inner TimeoutError misreport: cv Base.async_chat / chat_model Base.async_chat catch Exception -> no builtin TimeoutError can escape the call into wait_for. Clean.
- Harness: turn_deadline cancels run_turn via wait_for; gather children unwind (recorded) before take(). turn_loop breaks on boundary before charging - run stops anyway; report totals include estimate.

## Candidate findings (Low)
- L1 w2a_step0.py:844-846 cancelled_estimates: estimate uses max prompt_tokens of responses WITH usage; a turn whose cancelled call precedes every metered response (turn_deadline at first G wave, or all G cancelled and only non-G prompts recorded) charges cap only / a non-G prompt. Design-conformant (item 8); note only.
- L2 requested_cap None when vision_grounding_max_completion_tokens=0 (no cap) -> estimate prompt+0, finding prints "cap None". Not hit by lab TCM config (4096).
- L3 a turn_deadline during a streaming answer (create already returned) is not recorded as cancelled -> not estimated. Run stops anyway; only the run total underreports.

## Codex gpt-6-astra (profile default) — done, verdict SHIP WITH FIXES
- One finding (Codex: Medium VERIFIED): vision_pipeline.py:5727 `except TimeoutError` converts an inner TimeoutError into the grounding-timeout reply (repro: inner raises TimeoutError -> "**ERROR**: grounding request timed out after 600s" in 0.0001 s). Contradicts design item 3 "only the wait's own expiry".
- My verification: mechanism true. Reachability: cv Base/GptV4/OpenAI_APICV async_chat and chat_model Base async_chat catch Exception -> return **ERROR**; Zhipu4V (cv:635) and GoogleCV (cv:1401) don't catch but raise openai/httpx exceptions, not builtin TimeoutError. No live producer found -> downgraded to Low (contract deviation, latent).
- Codex confirmed: step1 measured-only projection is safe (response-ID equality already rejects cancelled calls); turn-deadline repro recorded all 3 in-flight calls; manifest/golden/oracle materialisation consistent; tests 98 harness + 145 combined (8 skip) + vendored 250 pass/2 pre-existing web/ failures.

## Version discrepancy settled
- App venv /ragflow/.venv in ragflow-go-lab-app:local and in running ragflow-go-app-api-1: openai 2.29.0, httpx 0.28.1, httpcore 1.0.9, anyio 4.13.0 (= brief). Codex ran /lab-python/bin/python (a separate interpreter in the image: openai 2.41.0, anyio 4.12.1), so its test counts come from that interpreter, not the app runtime.
- Codex in that interpreter: httpx.TimeoutException and openai.APITimeoutError are NOT subclasses of builtin TimeoutError -> supports Low for F1.

## Final
F1 Low (fix + pin): vision_pipeline.py:5716-5727 distinguish own expiry (asyncio.timeout cm.expired()) from inner TimeoutError.
F2 Low note: requested_cap None when grounding cap = 0 -> estimate prompt only, finding text "cap None".
Verdict: SHIP WITH FIXES (F1 non-blocking; operator alternative: ship with recorded gap).
