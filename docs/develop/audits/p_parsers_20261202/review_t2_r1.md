# T2 design review, round 1 of 2

Target: `T2_DESIGN.md` at `75687fe9c` (branch `p-parsers/t2`).

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.173.0), read-only. The calling agent checked every finding
against source and added F10 to F12. The tree was unchanged after the run except for this file.
The raw Codex output is at `/tmp/ragflow-go-codex-review-t2r1.out` (at the end of the file).

## Impact checked

- **CodeGraph CLI (Codex, run from the worktree).** It ran `codegraph callers` and `explore` on `forkTask`,
  `planRecords`, `requests_model_capability`, `admission`, `read_request`, `serialize_plan_result`, `judge`,
  `check_verdict`, `planEnvelope`, `validatePlanResult`, `checkVerdict`, `CheckAdmitAnswer`, `admitModels`,
  `ChatConfig`, `ChatEndpoint`, `ModelEndpoint`, `slotBase`, `runOnlyChecks`, `canonicalRange`, `canonicalFunc`,
  `ValidateRequest`, `_read_chat_config`, `load_chunk_service`, `install_figure_adapters`,
  `install_model_construction`, `chat_model_lookup`, `MetadataCapture`, `serialize_result`, `foldMetadata`,
  `forkPipelineResult`, `mergeDocMetadata`, `UpdateMetadataTo`, `SplitCombinedMetadataValues`, `pyvalue.Equal`,
  `get_llm_cache` and `set_llm_cache`, the three extras, and the web `refusesLlmExtras` and `RunRefusalNote`.
- **CodeGraph CLI (the calling agent).**
  - `codegraph callers foldMetadata` returned 2 callers: `run` (`runner.go:504`) and
    `TestFoldEqualsApplyingEachRangeInTurn` (`runner_test.go:543`).
  - `codegraph callers forkPipelineResult` returned 2 callers: `runForkDocument` (`fork_document.go:280`) and
    `fork_document_test.go:55`.
- **Readers of `Output.Metadata`.** These are `runner.go:504`, `fork_document.go:298` and `runner_test.go:441-443`.
  `fork_document_test.go:55` builds the field.
- **Readers of `Result.DocumentMetadata`.** These are `runner.go:608-609` and `validate_test.go:238-243`. The outline
  result golden also passes through `runner_test.go:30-42` and `fork_redelivery_test.go:165-178`. The design does not
  list these two sites.
- **`PipelineResult.Metadata`.** Its only consumer is `docState.apply` (`doc_state.go:63-64`).
- **Grep for literals only.** It covered `get_llm_cache` and `set_llm_cache` across the vendor tree, and
  `llm_extras` across Go, Python, TS and TSX.
- **Serena.** Not used. Codex used CodeGraph `explore` and direct reads for the method-value and field-reference gaps.

## What holds (verified)

- **D1.** The fork overwrites `llm_id` with `parser_config.llm_id or ctx.llm_id` (`th.py:995-996`) before
  `build_chunks`. The extras and the TOC both read `ctx.llm_id`:
  - the extras at `cpp.py:102`, `:144` and `:224`;
  - the TOC at `th.py:1340`.
- **Correction to the brief's hard facts.** `th.py:454` and `:560` belong to RAPTOR and GraphRAG, not to the TOC.
  The design's §2.2 is right.
- **`chunking_config.llm_id` and `forkTask` stay unchanged.** Both carry `in.Defaults.LLMID` (`runner.go:1013`,
  `:1036`). The design keeps them, and the overwrite applies only inside Python's `build`. Plan, admit and parse
  read the same `parserConfig` map.
- **D2.** One guard reaches every backend producer: plan and admit through `admission()`, and parse through
  `read_request`.
- **D3.** The run's `admitModels` comes before the purge (`runner.go:374` against `:408`).
- **D4.** The three directions match the fork:
  - W1 is `update_metadata_to({"outline"}, stored)` (`chunk_builder.py:152-154`);
  - W2 is `enforce_declared_keys(stored, fresh, schema)` (`dms.py:552-566`);
  - W3 is `update_metadata_to(stored, built_in)` (`cpp.py:303-307`).
- **The split and the store write.** `update_document_metadata` splits on every write (`dms.py:613`) and replaces
  the stored object fully (`:660-686`). Codex reproduced the ten outcomes of Appendix A.
- **D6.** Patching `cpp.get_llm_cache` and `cpp.set_llm_cache` covers the parse path. The other bindings are not
  reachable from `build_chunks`:
  - `generator.gen_json` and `gen_json_validated` import the cache at call time, and the three extras do not call
    them;
  - the other import-time bindings are in tags, the legacy executor, RAPTOR and GraphRAG.
- **D9 layer 4.** A direct probe of the keyword coroutine (Codex) propagated `SideEffectDenied` and cancelled a
  blocked sibling. The lab's `openai` sets `follow_redirects=True` (`_base_client.py:838`), so L4's redirect setup
  can produce the denial.

## Findings

| # | UNIT | Sev | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|---|
| 1 | U1 / D3 | Medium | FAIL | `chat_llm_id` is emitted for every judged document, and §4.1 bounds it at 512 characters. No rule says what happens to a longer string. In admit mode, `check_verdict` runs in `Worker.handle` outside the per-document handling, so one document ends the worker's frame of up to 256 documents. In plan mode it fails `plan_result`. Either way it also hits documents **without** extras, which the fork parses. | `canonical_admit.py:133-140`, `:108-121`; `T2_DESIGN.md:306-312`, `:480`; `canonical_index.py:122-123` (`ref` ≤ 512) | Make an over-long (or empty-after-or) id document-local: `""` plus the refusal by name when extras are needed, and `""` with no refusal otherwise. Add 512 and 513 cells to V6. |
| 2 | U2/U3 / D9 layer 2 | High | FAIL | The design says a provider error on a metadata chunk "contributes nothing". That is false. `gen_metadata` returns `**ERROR**: … - Error code: 500 - {body}`, and `json_repair.loads` turns that text into the JSON body. Under an open schema it becomes permitted metadata. Pin L2b's "no `extracted` write" then fails. This is fork behaviour, so the lab must follow it, but the contract and the pin are wrong. | `chat_model.py:621-622`, `:804-807`; `generator.py:2242`; `metadata_utils.py:555-590`; `chat_stub.py:477`. Lab-runtime probe: `json_repair.loads("**ERROR**: … 500 - {\"error\": {...}}")` returned `{'error': {...}}` | Rewrite §2.5, the layer 2 row of §7, and L2b and O4 to the fork's actual outcome, with a closed-schema cell and an open-schema cell. Any lab-side change needs an explicit parity decision and a register entry. |
| 3 | U4 / D4 | Medium | FAIL | The replay's value model is not specified. `pyvalue.Equal` takes only `bool`, `*big.Int`, `float64` and `*Dict`, while the replay decodes `json.Number` and `map[string]any` (`metadata.go:35-46`), so enum membership is wrong unless the values are converted. Python's `dedupe_list` keys on `str(item)` in insertion order, while Go's `PythonStr` sorts map keys. So `[{"a":1,"b":2},{"b":2,"a":1}]` keeps two items in Python and collapses to one in Go. | `pyvalue/equal.go:60-66`; `common/python_str.go:70-80`; `metadata_utils.py:343-352`; `T2_DESIGN.md:356-360` | Specify the comparison conversion, which keeps the stored spelling. Specify order-preserving dict rendering for dedupe. Add both cells to M7 and M10. The dedupe issue also exists today in `SplitCombinedMetadataValues`, which is a register candidate. |
| 4 | U5 / D8 (`c596fb10c`) | Medium | FAIL | The property T2 relies on does not hold. Go's `ModelEndpoint` checks only the host after the last `@`. Python 3.13's `urlsplit` raises `ValueError: Invalid IPv6 URL` for any `[` or `]` in the netloc. `http://a[@h:80/v1` passes `ChatEndpoint` and `slotBase`, then fails in the child after the purge as `runtime_failure`. Separately, admission does not bound `profile` or `runtime_model_name` (≤ 512 in both readers). | `endpoint.go:38-60`; `chatmodel.go:376-393`, `:482-505`; `visioncanonical/index.go:247-259`; `canonical_index.py:76-82`, `:124-127`. Lab-runtime Python 3.13.11 probe: both `http://a[@h:80/v1` and `http://u]@h/` raise ValueError | In stub mode the base is the operator's stub URL, so the user-data reach is cloud mode (T3). The same gap exists today for the TOC and image slots. Fix it in `ModelEndpoint` (refuse brackets in the netloc) and run the slot's reader checks in admission. Pin it with W4. |
| 5 | U1/U5 / D1 | Medium | FAIL | The resolver Go reuses is narrower than the fork. The fork admits a `tenant_model` id whose provider belongs to a tenant the caller has joined. Go's `byID` refuses every foreign provider (`ErrChatForeignProvider`). Document-level ids that are `tenant_model` ids exist in production (Q2: 18 documents). | `tenant_model_service.py:645-650`; `chatmodel.go:252-254` | Port the joined-tenant rule with a golden case, or record a deviation with its reach. The limit already exists for the TOC and enrichment lanes. |
| 6 | U7w / D2 guard 2 | Medium | FAIL | The producer list for the renamed refusal is incomplete. It misses the metadata control (`configuration/common-item.tsx:1819`, `code="llm_extras"` with `refusesLlmExtras`) and the message map (`components/run-refusal-note.tsx:10`). It also misses the consumers of the removed `AutoExtrasNote` (`chunk-method-dialog/index.tsx:60`, `:490`; `configuration/naive.tsx:32`, `:82`) and three tests: `save-body.test.tsx:115`, `run-refusals.test.ts:41-59` and `document-dialogs.test.tsx:318-322`. | `grep llm_extras` (web) | Enumerate all of these in §6 and state the new behaviour of the metadata control. The backend split is complete. |
| 7 | U8 / O3 | Medium | FAIL | O3 cannot run on today's export and compare path. The fork export dumps every collection, including `ragflow_doc_meta_<tenant>`. The lab export keeps only `ragflow_<tenant>[_*]`, so `collections.only_a` fails. The comparator's ignore list works on top-level payload keys, so it cannot drop the nested `meta_fields.update_time`. | `oracle_export.py:85-87`; `lab_export.py:43-44`; `oracle_compare.py:39-48`, `:112-117` | Add a dedicated metadata-record export and compare. Pass `--ignore-collections` for the doc-meta collection, and list this in §10.6. |
| 8 | U8 / oracle fixture | Medium | FAIL | The fixture does not give one marker per chunk. With one short sentence per page, `naive_merge` groups paragraphs up to `chunk_token_num`, so a 12-page range becomes one or very few chunks with several markers each. The per-chunk bites (O1 swap, O4 "chunk k") and the "every chunk has its own marker" claim then do not hold. The fitness check names the request count, not the shape of the chunks. | `rag/nlp/__init__.py:2124-2137` (merge by token budget). Read, not executed | Specify page text above `chunk_token_num` (or a wrapped custom delimiter on both sides). Add a fitness assertion: at least 2 chunks per range, and exactly one marker per chunk. |
| 9 | U2/U8 / oracle digest | Medium | NOTE | The fork's LiteLLM chat path sends `user` from the task's Redis-only `user_id` (`current_llm_user`). The lab never carries it, and the oracle reads `get_task` directly, so equal digests hide the difference. This path serves the OpenRouter tenant default of four of the five census documents. | `chat_model.py:3305-3313`; `task_executor.py:428-431`, `:3566`; `task_service.py:841-849` | Record it as a deviation (it also applies to the TOC today), or carry it across the wire with a golden. It matters for T3's cloud mode. |
| 10 | U1/U2 / pins | Low | FAIL | Some named mutants survive their own pins. V9's `len != 12` mutant is killed only by a valid 14-key frame, which V9 does not feed. V5 lacks `[]` and `{}`, and V6 lacks a truthy number. G5 lacks "tags + a chat extra + a valid slot". L3b and L4 name no lab-side mutant. L4 does not assert that a sibling was pending. V3b does not separate the dataset-level toggle override (document true, dataset false). | `T2_DESIGN.md:733-751`, `:799-800` | Pin table only. |
| 11 | D9 layer 2 | Low | NOTE | "Followed" overstates parity. Production does not set `ENABLE_TIMEOUT_ASSERTION`, so the fork's `@timeout(60*80)` on `build_chunks` never fires there. A slow endpoint ends DONE in the fork and `deadline` in the lab. The 80-minute budget comes from T1. Extras are a new producer of long parses. | `connection_utils.py:64-72`; `chunk_service.py:139`; read-only `docker exec ragflow_test env` (variable absent) | Record it in §8 as a deviation with its reach. |
| 12 | D4 / §1 | Low | NOTE | The impact table leaves out two readers that the removal of `document_metadata` reaches: `runner_test.go:30-42` and `fork_redelivery_test.go:165-178`, which validate the recorded outline result. | Codex impact pass | Add both to §1 and §4.3. |

## Verdict

**REVISE.** D1, D2, D5 and D6 are correct and complete, and the merge directions of D4 match the fork. Before an
implementer starts, the design needs these corrections:

- the layer 2 metadata contract (F2);
- the handling of the verdict's length (F1);
- the replay's value model (F3);
- the admission-before-purge gaps in the endpoint and slot (F4);
- the authorization scope of the resolver (F5);
- the web enumeration (F6);
- the oracle's O3 path and fixture (F7, F8).

F4, F5 and F9 also exist today for the TOC or image lanes. T2 adds a new reach for each.
