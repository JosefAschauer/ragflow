Reviewer: codex gpt-6-astra (profile: default) + in-model verification of every finding (Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/329063e0-9d97-4640-9cd5-c2441c7c0a67/scratchpad/codex_rc19_r2.out, exit 0; `git status --short` unchanged afterwards: only the pre-existing untracked entries)

# RC-19 audit v2 review (round 2 of 2, final)

## Verdict
ACCEPT-WITH-GAPS. Codex voted REJECT. I accept because each remaining defect is bounded and has an exact correction (below), and this is the last round.
The design brief must carry these corrections as inputs. No third audit round.
- Corrections to apply: code_exec.py:112 S->R; invoke.py:87 P3->R (it gates :236); redis_conn.py:203 set_obj S->U (two non-native callers).
- Revised counts: R 15 / U 21 / P3 11 / D 19 / S 309 = 375. Codex's tally (14/21/12/19/309) is the same with invoke.py:87 still counted as P3.

## Resolved round-1 findings
| R1 | Status in v2 | Evidence (re-read this round) |
|---|---|---|
| 1 sidecar serializers | Resolved | canonical_query.py:102-113: encode_frame maps TypeError to output_type. canonical_index.py:869 and canonical_plan.py:455 call json.dumps, and canonical.py main catches BaseException at :425. canonical.py:326 uses stock JSONEncoder.iterencode. |
| 2 pins under /lab-python | Resolved as a design obligation (no pin exists yet) | v2 s6, s8.6, extra (c) |
| 3 sandbox providers | Resolved | code_exec.py:336-341 takes get_variable_value -> :369 sandbox client -> local:120, ssh:178, tenki:204, aliyun:234, ucloud:386 (via _prepare_script :188). e2b.py ignores arguments (no sink). |
| 4 code_exec json= | Resolved | CodeExecutionRequest.arguments is `dict | None` (code_exec.py:211), so model_dump keeps raw objects -> :415 |
| 5 rdbms | Resolved | rdbms_connector.py:394-395 and :428-429 dump nested values; :481-483 logs the failed row and skips it |
| 6 graphrag | Resolved | utils.py:456/511 get the set_graph attribute dicts; :598/:616 dump node_link_data of the same graph; index.py:1821 is U too |
| 7 NaT | Resolved; pre-existing, its own register item (RC-20) | v2 s5 |
| 8 canvas_app:299 | Resolved, and the remaining uncertainty can be dropped | canvas_app.py:53 imports canvas_service.completion as agent_completion. Its only yield (canvas_service.py:410) is a str, so the non-str branch is dead. |
| 9 import-time capture | Resolved, on round-1 probe evidence (not re-run) | API-server import order is still unprobed |
| 10 harness | PARTIAL | See M4 below |
self_managed.py:158 is upgraded from [I] to VERIFIED: :146 puts `arguments` directly into `payload`.

## Remaining or new misclassifications
| # | Sev | File:Line | Defect | Failure scenario | Status |
|---|---|---|---|---|---|
| M1 | High | vendor/agent/tools/code_exec.py:112 (render_canonical_content); producer :503-507, :575-583 | This site is marked S on the grounds that "the result is parsed from JSON stdout". Without result metadata, _deserialize_stdout falls back to ast.literal_eval, which returns sets. normalize_output_value (:75-80) recurses into lists and dicts only, so a nested set reaches json.dumps at :112. | Sandbox prints `{'x': {1, 2}}`. Today this yields `{"x": [1, 2]}`; with stock dumps it raises TypeError from build_code_exec_contract (:195) or _apply_business_output (:599). The same set also goes out as `raw_result` (:587) into canvas variables and reaches the downstream R sinks. Reclassify as R. | VERIFIED (code read; Codex ran the extracted function) |
| M2 | High | vendor/agent/component/invoke.py:87 (+ :100, :164-175, :236, :251) | :87 is the validation gate on the same chain as R :236. JSON mode runs _coerce_json_arg_if_possible on every argument before _send_request, and a dumps failure raises ValueError at :100. Two v2 claims are therefore wrong: s8.3 ("the requests namespace keeps the three json= bodies working") and s8.4 ("refusal at :87 is the intended behaviour"). The second also contradicts v2's own R classification of :236. | An Excel date variable in an Invoke JSON body is accepted today. Under the narrowed patch the component fails before any request is sent. Reclassify :87 as R (it leaves P3). | VERIFIED |
| M3 | Medium | vendor/rag/utils/redis_conn.py:203 (set_obj) | Kept S on the claim that "only one of ten callers feeds non-native data". Two callers pass raw values: agent/canvas.py:1081-1086 (tool result) and api/apps/restful_apis/agent_api.py:2379 (append_webhook_trace). The webhook trace receives raw canvas.run events at :2414 and :2483, the same data class as R canvas_app.py:239. set_obj catches every exception (:202-207) and returns False (:208), and neither caller checks the return value. | Webhook test mode on a canvas with an Excel date column: the trace write fails silently and the webhook trace view loses events. Reclassify as U. It would be R by the canvas_app:239 precedent, but neither round traced whether node_finished events actually carry raw Timestamps, so canvas_app:239's own R is partly inferred. U holds until the difference detector settles it. | VERIFIED (code); runtime SUSPECTED |
| M4 | Low | v2 s6 (harness) | In-process vendor loaders are missing: gen_chat_resolution.py:19-27 (load_index_modules), q1e_fq20_recompute.py:27-29 (load_query_modules; json.dumps(out) :68), oracle_run.py:103 (json.dumps(snapshot) as a gate on build_chunks output; vendor imports :122, :193), q1e_prod_retrieval.py:908/:953. Codex adds that render_toc_fixtures:96, gen_toc_cases:26, sv_vector_oracle:106 and chat_env_probe:13 call load_index_modules explicitly, so their reach is static, not "depends on load_* calls". | The arguments read as native, so no break is expected. The gap is in the enumeration. | VERIFIED (reach); S by read |

## Sample of S sites (36 sites: Codex 18 + reviewer 18)
Wrong: only code_exec.py:112 (M1) and redis_conn.py:203 (M3).
Held as S:
- Codex: code_exec.py:682; jin10.py:70,81,96,129; tushare.py:61; browser.py:100,438; canvas.py:1004; docs_generator.py:147; agent_with_tools.py:234; llm.py:444; artifact_gold_service.py:78; gold_set_service.py:57; file_commit_service.py:397; dingtalk_ai_table_connector.py:301; canvas_service.py:373.
- Reviewer:
  - agent_api.py:361,366,1030,1048,1244,1587,1655,1777,2121,2405,2525. Webhook :2405 body comes from json.loads of the template, and :2525 is a str/int dict.
  - conversation_service.py:260,307,308,339,342,381.
  - bot_api.py:339,340; search_api.py:243,249; chat_api.py:1468,1531,1788.
  - dialog_service.py:1146; dataset_api_service.py:3835; memory/services/query.py:114.
  - task_executor.py:881,2029,2072,2104,3292 (the get_task fields at task_service.py:240-265 contain no DateTimeField), :3484.
  - deepdoc json_parser.py:45,140.
  - canvas_replica_service.py:59 and user_canvas_version.py:36 (P3) are fed from Graph.__str__, which uses default=_serialize_default (D, canvas.py:152-156), so their input is native.

## Count reconciliation
- 375 AST sites (rows.json, length 375 confirmed) + 105 under vendor/test. 62 AST json= sites + invoke.py dynamic = 63. v2's class sums are arithmetically correct (13+20+12+19+311 = 375), but the classifications need M1-M3: R 15, U 21, P3 11, D 19, S 309.
- S_list.txt (317 sites) is the v1 list: it still contains the 5 sandbox sites, rdbms 395/429 and graphrag 456/511. Regenerate it from the corrected classes before the design uses it as the reach list.

## Impact checked
- Codex (codegraph CLI from /home/jo/rf/ragflow_go):
  - `codegraph impact CustomJSONEncoder`: 62 affected symbols, incl. api utilities, DB serialization, app imports, gen_retrieval_goldens.
  - `codegraph node --file` on the 5 sandbox providers, self_managed.py, code_exec.py, invoke.py, sandbox/client.py, rdbms_connector.py, graphrag/utils.py, graphrag/general/index.py.
  - `codegraph explore`/`node` on encode_frame and the index/plan serializers, bootstrap, validate, and the named harnesses.
  - `codegraph callers` on render_canonical_content, set_obj, tool_use_callback, add_user_input.
  - `codegraph callers agent_completion` did not resolve the import alias; resolved by reading the import line (canvas_app.py:53).
- Reviewer (literal and dynamic-dispatch sweeps):
  - grep `set_obj(` over api/agent/rag/common/memory gives 13 callers. Each was read: canvas.py:1086 and agent_api.py:2379 are non-native; replica :91 and pipeline :105 (Graph.__str__ D) are native, connector_api and aimlapi are native.
  - grep of `canvas.run(` / `json.dumps(ans` over api/: canvas_app:239 R; canvas_service:410 R; agent_api:339,1765 D (default=_canvas_json_default); agent_api:375 goes to jsonify (Quart provider, unaffected).
  - grep of harness imports of canonical_bootstrap/activate/vendor (11 files).
  - Plain-Enum class sweep: values reach dumps through `.value` (provider_api_service.py:614 and others); no Enum-object S site found.
  - CodeGraph cannot see dynamic `getattr(requests, method)` (invoke.py:220) or the set_obj callbacks; these were covered by grep and reading.

## Remaining risk (final round)
(a) Regression risks the fix would introduce if left unaddressed:
1. M2: Invoke JSON mode stops accepting date variables (the :87 gate).
2. M1: CodeExec literal_eval sets (in the rendered content and in raw_result).
3. M3: silent trace loss in set_obj (webhook test trace, tool-call trace).
4. Output equivalence. A producer fix that is "serializable" but formats differently from CustomJSONEncoder changes persisted or hashed bytes. CustomJSONEncoder writes "%Y-%m-%d %H:%M:%S" (it drops tz and microseconds), "%Y-%m-%d", str(timedelta), list(set) in iteration order, and Enum.value. Concrete case: rdbms _build_content feeds content-hash document ids (rdbms_connector.py:397-399), so a format change re-ids every row and duplicates documents on the next sync.
5. The U families, API-server import order, bind-after-patch libraries (httpx2/curl_cffi) and unexercised harness paths stay unsettled. The difference detector sees only executed paths.
6. The oracle diverges by design. materialise_oracle (harness/q1e_prodbug.py:550-) restores the fork blob for every manifest lab_change file, so the production oracle keeps the global patch and the lab drops it. Any Run R/q1e comparison that crosses the R/U classes shows expected differences, and these must be declared, not discovered.
(b) Pre-existing:
- NaT (RC-20).
- The sidecar output_type bypass in query/admit, and the missing TypeError mapping in index/plan.
- The broad except in set_obj and in rdbms _yield_documents_from_query.
- agent_api.py:339/1765 already refuse datetimes. Their explicit default= replaces CustomJSONEncoder.default (JSONEncoder.__init__ assigns self.default), while canvas_app.py:239 accepts them, so the two agent SSE paths already disagree.

## Must-cover additions for the design
1. Invoke: run the :87 validation with the same encoder that requests' namespace uses (or fix the producer). Pin it: a date argument passes validation and is sent as a custom-encoded body.
2. CodeExec: normalise sets (and tuples inside sets) in normalize_output_value, or keep custom encoding at :112, and cover raw_result. Pin a stdout `{'x': {1,2}}` case.
3. set_obj callers: classify canvas.py:1086 and agent_api.py:2379 explicitly, and decide whether a failed trace write is logged, surfaced or encoded.
4. Output-equivalence pins for every producer fix: the bytes must be identical to today's CustomJSONEncoder output for datetime/date/timedelta/set/Enum, and for rdbms content-hash ids.
5. Vendoring and oracle:
   - Record the api_utils.py:54 change as a manifest lab_change (vendor_tool update/verify, `python3 -B`).
   - List the expected oracle-vs-lab differences for the Run R/q1e gates.
   - Add the RC-19 production fix steps to docs/develop/production_bug_register.md.
6. Harness: extend v2 s6 with the M4 processes, or state that they are out of reach.
7. Use the corrected counts and a regenerated S list (R 15 / U 21 / P3 11 / D 19 / S 309).
