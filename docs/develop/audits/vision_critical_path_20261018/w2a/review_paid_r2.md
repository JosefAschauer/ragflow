## Impact checked

Reviewer: codex gpt-6-astra (profile: default). Findings verified and extended in-model against the code.
Scope: plan `w2a/paid_design.md` at 8f6c43efd (v2). TIER complex, round 2 of 2 (final). Codex ran read-only and left the tree clean (`git status --short` unchanged). No key read, no DB query, no paid request.

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `worker_main` | codegraph callers | `main`; test_w2a_step0.py worker-control test |
| `run` | codegraph callers (file-scoped) | `main` only |
| `report` | codegraph callers | `run` (w2a_step0.py:947); report test |
| `evaluate_turn` | codegraph callers | `report` (:983); evaluation tests |
| `egress_targets` | codegraph callers | `probe` (:698); target-list test |
| `probe_failures` | codegraph callers | `report` (:966); four probe tests |
| `install_recorders` | codegraph callers | `worker_main` (:633); recorder test setup |
| `turns_of` | codegraph callers | `run` (:859); two turn-list tests |
| `Recorder` | codegraph callers + source | `worker_main` (:629); recorder tests. CodeGraph misresolves the worker instantiation to a Go homonym; the source confirms it. |
| `main` | codegraph callers | module entry |
| `OpenAI_APICV` (cv_model.py:756) | codegraph + factory-dispatch source | no direct callers; built by `TenantLLMService.model_instance` through `CvModel[factory]` (tenant_llm_service.py:309-313) |
| `OpenAI_APIChat` (chat_model.py:1265) | codegraph + source | built through `ChatModel[factory]` (tenant_llm_service.py:315-319); inherits `Base._async_chat`/`async_chat` (no override, :1265-1292) |
| `GptV4` / CV `Base` / chat `Base` | codegraph + inheritance source | `OpenAI_APICV` inherits `GptV4.async_chat` (:291-337), `async_chat_streamly` (:339-343), `describe_with_prompt` (:441) |
| `LLMBundle.async_chat` / `async_chat_streamly` / `async_chat_streamly_delta` / `describe*` | codegraph + call-site source | G1/G2 (vision_pipeline.py:5709-5710), A1 (DS:3683/3687), A2 stream (DS:3654), F1 (AF:164), S1/P1 via `gen_json_validated` (GEN:1620), X1 `describe_with_prompt` (VP:5859) |

Serena could not resolve the vendor Python files (ignored by its project config); callback and inherited-method gaps were checked directly against the source.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | paid_design.md:22-24, :77-78, :116-118; vendor rag/llm/chat_model.py:939-944; cv_model.py:90-94, :311-320 | **This one must be fixed before step 1.** `provider_error` only fires on `**ERROR**` strings, but the chat client (`OpenAI_APIChat` → `Base._async_chat`) turns an HTTP 200 with no choices or empty content into `("", 0)`. That is how OpenRouter reports a failed routed provider: `{"error": …}` in the body. The chat client neither retries nor returns `**ERROR**` here. Only the CV client handles this shape (`_no_choices_error`). Scenario: on A1, the routed provider fails with an in-body error. `LLMBundle.async_chat` returns `""` and F1 is skipped (<30 chars, AF:156), which is only a finding. The turn ends `ok=True` with no `provider_error`, and every remaining turn runs and spends on a run whose answer measurement is invalid. S1/P1 also burn their `gen_json_validated` retries on `""`. | In the SDK response recorder, an `AsyncCompletions.create` result with `choices` empty or `model_extra.get("error")` set counts as a provider failure. If no later successful response follows within the same LLMBundle call, it is a `provider_error` and stops the run. This covers the CV client's in-loop transient retry too, which can still succeed. An empty A1 answer on an ok turn is also a failure. Pin both on the real `Base._async_chat` path with an SDK result that has no choices. Separately, register the chat-Base swallow of in-body errors as a fork defect candidate in production_bug_register.md (production uses the same class). | VERIFIED |
| 2 | Medium | paid_design.md:77-80; vendor llm_service.py:624-684, :686-746; cv_model.py:339-343; chat_model.py:443-457 | The `**ERROR**` rule is a "starts with" test on a return value, and the LLMBundle streaming methods are async generators. CV streaming yields `ans + "\n**ERROR**: …"`, which starts with a newline even when `ans` is empty. `async_chat_streamly` yields cumulative text, so the error comes after earlier output. The chat-Base stream yields the error as its own chunk, followed by the int sentinel. Scenario: grounding yields no usable evidence, A2 streams (chat_calls.md:63), and the provider fails mid-stream. No `provider_error` is recorded, the stream result alone is a finding, and the next turn starts. Reach: A2 only (step 0 saw no streams). Spend stays inside the hard caps; measurement validity does not. | The generator wrapper checks each yielded `str` for the substring `**ERROR**` (not a prefix) and keeps yielding. For a coroutine, test `lstrip().startswith` on the result. For `describe_with_prompt_and_logprobs`, test element 0 of the returned tuple. Add pins for delta and cumulative yields, an error before any text, and an error after partial output. | VERIFIED (Codex #2; Codex executed the CV method offline: even an initial failure yields `"\n**ERROR**: …"`) |
| 3 | Medium | paid_design.md:138-139; decisions.md:71 (D15) | The step-1 token gate passes projections up to 8.75 M, but D15 approved "about 5-7 M tokens" with no 25 % allowance. r1 #4 asked for D15's upper bound. Scenario: sinusitis_a uses 650 k tokens, which projects to 8.45 M; the gate PASSes and steps 2-3 run automatically past the operator's stated number. Mitigating: sinusitis_a has G = 25, the maximum, so ×13 already over-projects. That is an argument to take to the operator, not grounds for raising the bound silently. | Gate at 7 M, or get an explicit D15 amendment for 8.75 M. | VERIFIED (Codex #3) |
| 4 | Medium | paid_design.md:113, :143-145; w2a_step0.py:644-676 | Steps 2-3 never stop on tokens. The only token check is the step-1 projection from one first-turn case. Follow-up turns carry the conversation (P1, prior-turn excerpts in A1, chat_calls.md:56, :62), so their prompts are larger than sinusitis_a's. The call and attempt caps bound calls, not tokens. Scenario: the follow-up and non-stream turns run larger than projected, cumulative spend passes D15's 7 M, and nothing stops before the last turn. | In paid mode, the worker sums SDK `usage.total_tokens` across steps and starts no further turn once step 1 + steps 2-3 so far + (that sum ÷ turns run) would pass the D15 bound. The driver passes step 1's total in as an argument. Pin it. | VERIFIED (mechanism absent); magnitude SUSPECTED |
| 5 | Low | paid_design.md:22-24, :74-78; vendor cv_model.py:441-446; vision_pipeline.py:5857-5861 | The hard fact "terminal provider errors are returned, not raised" is false for `GptV4.describe`/`describe_with_prompt`. They call the sync SDK and raise, and `expand_vision_hits` catches the exception and continues, so the turn ends ok. Reach: X1 runs only when multimodal is not active (chat_calls.md:69, "TCM with multimodal active → never"), so it is off the verified path. Codex rated it High; downgraded for reach. | Correct the hard fact. In paid mode the LLMBundle wrapper records any exception leaving a chat method (class name only, re-raised) as `provider_error`. Pin it. | VERIFIED (code); reach Low |
| 6 | Low | paid_design.md:140-142; vendor dialog_service.py:2532-2548, :2700-2710; vision_pipeline.py:4058-4072 | The design describes image-cap discovery retries as "attempts > ids". Those retries and the in-batch transient retries (`_GROUNDING_BATCH_RETRY_ATTEMPTS`) are driven by a `**ERROR**` string from `GptV4.async_chat`, so each one is a `provider_error` and stops the run after the turn, even when the retry recovers. This is a conservative false stop, not a spend risk. The learned cap is process-local (VP:4067), so step 1 and step 2-3 workers each rediscover it. | Say plainly that a recovered `**ERROR**` stops the run (an operator decision), or record recovered calls as a finding and only an unrecovered LLMBundle call as `provider_error` (the same rule as #1). | VERIFIED |
| 7 | Low | paid_design.md:75 | The design says the client class comes "from the wrapped instance's owner", but the openai `AsyncCompletions` instance only holds the `AsyncOpenAI` client (`_client`), which has no reference back to `OpenAI_APICV`/`OpenAI_APIChat`. | Specify the mechanism: the vendor stack file (`rag/llm/cv_model.py` vs `rag/llm/chat_model.py`, already in `vendor_stack`), or a client-id → model map tagged at `install_recorders`. The step-0 re-run check (§3) catches a wrong attribution. | VERIFIED |
| 8 | Low | paid_design.md:137-138; step0/step0_summary.txt (sinusitis_a G1 25) | `20 ≤ G ≤ 25` is the range across cases. For sinusitis_a, retrieval is deterministic and needs no LLM, so step 0's G = 25 is the baseline. G < 25 would point to a retrieval divergence, which the gate passes. | Require G = 25 for step 1, or state why a deviation is tolerated. | VERIFIED |
| 9 | Low | paid_design.md:80, :130-133; docker/compose.w2a-step0.yml (command `--out /w2a-out`, mount `w2a/step0`) | The free step-0 re-run requires a response id and client class on every stub call, but item 3 says only paid mode reports them. Run as specified, the compose command also overwrites the committed step-0 evidence files (tracked in git, so they can be recovered). | Have stub mode write the `responses` file too, and run the re-run with `--out /w2a-out/rerun` (a full command vector). | VERIFIED |

## r1 → v2 disposition

| r1 | v2 assessment |
|---|---|
| 1 | **The correction is right.** The dialog's `vision_grounding_id` is a 3-part ref, so `get_text_generation_model_config_by_name` tries IMAGE2TEXT first (joint_services/tenant_model_service.py:196-200). `image2text` normalizes to `vision` (api/utils/model_utils.py:24-27) = bit 8, and `bin_and(8) > 0` matches model_type 9 (= CHAT\|VISION, common/constants.py:102-111). The config carries `model_type` `image2text` (:593), so `model_instance` builds `CvModel["OpenAI-API-Compatible"]` = `OpenAI_APICV`. The chat model resolves as CHAT (DS:1170-1186) to `ChatModel["OpenAI-API-Compatible"]` = `OpenAI_APIChat`. Registry precedence (rag/llm/__init__.py:176-199): `Base` subclasses are registered after `LiteLLMBase`, so they win, and only one class per module claims the factory (cv :757, chat :1266). Both call `chat.completions.create` directly. Not litellm. |
| 1b | Correct. The CV client's `AsyncOpenAI` has no `max_retries` (SDK default 2); the chat client sets `max_retries=0` (chat_model.py:321-322). Every attempt goes through httpx `_send_single_request` and is counted. |
| 2 | Correct: preflight on egress_before and rerank_before, and a per-turn RC-21 stop. |
| 3 | Incomplete: #1, #2 and #5 above. The coroutine `**ERROR**` returns of both clients are covered. |
| 4 | Executable gate specified. Its token bound (#3) and G floor (#8) need adjustment. |
| 5 | Fixed: value-level redaction with regexes that stop at quotes, and per-line stderr. |
| 6 | Fixed (free re-run); see #9 for the evidence path. |
| 7 | Fixed: `umask(0o002)` plus a 2775 parent. |
| 8 | Fixed: unknown ids stop the driver; the repeats come from the full case list. |
| 9 | Fixed: the deadline stops the run and is C3 evidence. |

## Verified clean

- No path past the 40-call / 60-attempt per-turn caps: the counters are locked and checked before dispatch (w2a_step0.py:375-385, :436-445), they include hidden SDK retries and discovery retries, and `SideEffectDenied` is a BaseException, so neither `GptV4.async_chat`'s `except Exception` (cv_model.py:336) nor Base's handlers swallow it.
- No worker restart: the compose file has `restart: "no"` and the driver never relaunches. 1 + 10 + 2 = 13 turns, matching D15's 349 ≈ 13 × 27. The rerank controls are local and free.
- The probes are TCP connect only. The paid route moves to REACHABLE, and `172.31.250.10:80/8000` and `openrouter.ai:80` stay in FIXED_BLOCK (:100-101).
- A class-level wrap works: openai 2.41.0 defines concrete `Completions.create` / `AsyncCompletions.create` (completions.py:1204, :2767), and both clients' `chat.completions` instantiate those classes.
- `answer_stub.classify` is a pure standard-library function (answer_stub.py:13-19, :75-87), safe to import before `isolate`.
- No OpenRouter-specific request on this path beyond chat completions: `model_meta` is the model-list path, not answer mode.
- `--non-stream ""` yields `()` (w2a_step0.py:859).

## Tests touched

None (plan review). Pins missing from the shape table: an SDK result without choices or with an in-body error on the chat path (#1); `**ERROR**` inside streamed yields, both delta and cumulative, with and without prior text (#2); the token bound at 7 M (#3); the cumulative token stop (#4); an exception leaving an LLMBundle chat method (#5); the G = 25 gate cell (#8).

## Remaining risk

- **Pre-existing (fork behaviour), not closed by v2:** in-body gateway errors on the chat client come back as an empty answer (#1); a fork defect candidate for the bug register.
- **Pre-existing gap, not closed by v2:** streamed `**ERROR**` detection (#2) and raised `describe*` errors (#5).
- **Regression introduced by v2:** the 25 % token allowance over D15 (#3).
- **Pre-existing:** no cumulative token stop (#4). D15 makes calls and attempts the hard caps and tokens an estimate.
- **Regression introduced by v2 (wording):** discovery and transient retries now stop the run through `provider_error` (#6), and the design text describes them as attempts > ids.
- **Pre-existing:** a cap denial inside a parallel `gather`, and cancellation on `turn_deadline`, are unpinned (recorded in the design).
- **Pre-existing validation limit:** the model identity (model_type 9, factory) comes from the main agent's SELECT; this review traced it through the source only.

## Verdict

ACCEPT WITH CHANGES. Codex: ACCEPT WITH CHANGES. #1 must land before step 1: it is the one way a run keeps spending with every turn `ok` while the answer calls fail. Fold in #2-#4 with their pins. #5-#9 are corrections to the text and the specification. No container-spec, cap or scope change is needed.
