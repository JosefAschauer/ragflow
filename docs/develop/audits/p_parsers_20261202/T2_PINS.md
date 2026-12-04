# P-PARSERS T2 pins: checklist and results (2026-12-03)

The pin table of `T2_DESIGN.md` section 9, one row per pin. Each pin is written, run green, then its mutation is
applied and the pin must fail. Go mutants are a mutated copy of the file overlaid read-only into the builder
(`BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`); the worktree's source stays untouched.
Sidecar mutants are a mutated copy mounted over `/sidecar/<path>` in a throwaway lab container.

Tiers: "unit" = `bash build.sh --test` through `docker/go-lab-test.sh` from the worktree (`GO_LAB_BUILD=build-u2adm`,
under the shared `.unit.lock`); "lab" = the sidecar module in the lab image (`/lab-python/bin/python -B`, 3.13.11)
in a `docker run --rm` container with the worktree's `vision_sidecar` mounted over `/sidecar` (proved: a probe file
created in the worktree is visible in the container and absent from the main checkout); "host" = the named file
under host Python 3.10.

Columns: pin, cell, mutant, killed (yes/no), command. A build failure never counts as a kill: such a mutant is
restated so that it compiles and run again.

## Impact checked (before any edit)

Run from the worktree with its own CodeGraph index. Serena is not available to this implementer's tool set; the
method-value gap was closed by `grep` for non-call references of each Go symbol (none found).

### U10

| Symbol | `codegraph callers` | `codegraph impact --depth 2` | Non-call references |
|---|---|---|---|
| `visioncanonical.ModelEndpoint` | `ChatEndpoint` (`chatmodel.go`), `buildConfig` (`forkquery/route/models.go`), `EndpointAllowed` (`route.go`), `TestModelEndpoint` | 15 symbols: `ChatEndpoint`, `admitModels`, `PrepareEnrich`, abstain `resolveModel`, `buildConfig`, `byID`, `providerInstance`, `EndpointAllowed`, `reachable`, and their tests | none |
| `visioncanonical.AbstainModelEndpoint` | `validAbstainSlot`, abstain `resolveModel`, `TestAbstainFramesAgreeWithTheSidecarReader` | 6 symbols (adds `valid`, `ab`) | none |
| `forkrun.ChatEndpoint` | `admitModels` (x2), `PrepareEnrich`, abstain `resolveModel`, `toc_test.go`, `figure_test.go` | 15 symbols (adds `run`, `admitResources`, `VisualGraphInput`, `prepareForkEnrichment`) | none |
| `forkrun.slotBase` | `admitModels` (x2), `PrepareEnrich`, `TestModelEndpointRule` | 12 symbols | only the test's error text |
| `enrichmentRulesVersion` | `grep`: `CodeIdentity`, `identityOwned`, the digest test | — | — |

Consequence: the endpoint rule reaches every lane of guard 5 (section 6); the 512 bound is placed in `slotCheck`
(the three ingestion callers of `slotBase`) and in `SlotNames` on the abstain lane, which has no base bound.

## Baselines (before any edit)

- `gt.sh ./internal/visioncanonical/...`: ok.
- `gt.sh ./internal/ingestion/forkrun/... ./internal/ingestion/service/... ./internal/forkquery/route/...
  ./internal/forkeval/abstain/... ./internal/ingestion/forkindex/...`: all ok (rc 0).

## 9.7 Endpoint rule and slot bounds (U10)

| Pin | Cell | Mutant | Killed | Command / evidence |
|---|---|---|---|---|
| EP1 | every case of `model_endpoint_cases.json` (81 cases, generated in the lab runtime) | today's `ModelEndpoint` (before the port) | yes | `TestModelEndpointMatchesTheSidecar`: 11 failures, among them `http://a[@h:80/v1`, `http://u]@h/` accepted, `http://[v1.foo]:80/` refused, the 4301-digit port accepted |
| EP1 | same | remove the bracket check | yes | `EP1-no-bracket`: `TestModelEndpointMatchesTheSidecar`, `TestModelEndpointNFKCOverEveryCodePoint` |
| EP1 | IPvFuture cases | bracket host never IPvFuture | yes | `EP1-no-ipvfuture`: `TestModelEndpointMatchesTheSidecar` |
| EP1 | 4301-digit port | drop the 4300-digit cap | yes | `EP1-no-portcap`: `TestModelEndpointMatchesTheSidecar` |
| EP2 | the generator's output equals the files | change one stored outcome (and drop one NFKC range) by hand | yes | lab `test_canonical_index.ModelEndpointGoldenTests`: both tests FAIL with the edited files mounted |
| EP3 | `http://a[@h:80/v1`, `http://u]@h/`, `http://[h/`, `http://h]/` | test only the host after the last `@` (today's code) | yes | see EP1 row 1 |
| EP3 | same | lone brackets admitted | yes | `EP3-lone-bracket-ok` |
| EP3 | `http://x[v1.foo]/` | text before the host's `[` admitted | yes | `EP3-after-last-at-only` |
| EP4 | TOC and image lanes: profile 512 / 513, runtime name 512 / 513 (multibyte characters), via run and re-parse admission | `slotCheck` bounds only the base | yes | `EP4-base-only`: `TestModelEndpointRule`, `TestEndpointRefusedBeforeThePurge`, `TestPrepareEnrichAppliesTheSlotCheck` |
| EP4 | same | bound at 511 | yes | `EP4-bound-511`: the three tests |
| EP4 | same | count bytes, not characters | yes | `EP4-bytes`: the three tests |
| EP4 | TOC lane | leave the lane on the old check (`slotBase`) | yes | `EP4-toc-lane-old`: `TestEndpointRefusedBeforeThePurge` |
| EP4 | image lane | same | yes | `EP4-image-lane-old` |
| EP4 | enrichment lane (setup `CodeModel`) | same | yes | `EP4-enrich-lane-old`: `TestPrepareEnrichAppliesTheSlotCheck` |
| EP4 | abstain lane (`resolveModel`, cloud mode) | no name bound | yes | `EP4-abstain-no-names`: `TestABSlotRule` (`profile 513`, `runtime name 513` exit 0) |
| EP4 | abstain lane, a 300-byte path in the base | apply the base's 255-byte bound to the abstain lane | yes | `EP4-abstain-base-bound`: `TestABSlotRule` (`long base: exit 1`) |
| EP4 | extras lane | — | — | U5 (W4) |
| EP5 | abstain, cloud mode: bracket base refused, tab base accepted | `AbstainModelEndpoint` keeps `net/url.Parse` | yes | `EP5-abstain-net-url`: `TestAbstainModelEndpointIsTheSharedRule`; `EP5-abstain-net-url-cmd`: `TestABSlotRule` |
| EP5 | query worker `EndpointAllowed`: bracket base refused, tab base accepted | a copy of the old rule (host after the last `@` only) | yes | `EP5-route-old-rule` (overlay built by hand, `strings` import added): `TestEndpointAllowed` (`http://a[@model-egress:18080/v1` = true) |
| EP5 | query worker `buildConfig` | same | yes | `EP5-buildconfig-old-rule`: `TestBuildConfigAppliesTheEndpointRule` |
| EP5 | every frame of `abstain_frames.json` gives the same `host:port` as before the rebuild | — | — | One-off comparison: a temporary dump test logged `AbstainModelEndpoint` over the 22 frames with a slot (accepted and refused) before and after the rebuild; `diff` empty (22 equal lines). The dump test was then deleted. The durable pin is `TestAbstainFramesAgreeWithTheSidecarReader` (green), which compares each accepted A/B frame with the sidecar's own endpoint |
| EP6 | the existing lane goldens and tests (`go_toc_index_request.json`, `go_parse_request_image.json`, the enrichment and abstain goldens) | refuse a name of a length the goldens hold (bound 1) | yes | `EP6-name-bound-small`: `TestFigureResolvedStubSlot`, `TestFigureCloudModeNeedsTheImageKeyBeforeThePurge`, `TestFigureSameProviderTwoSlots`, ... All existing tests green on the final code |
| EP7 | every code point except the surrogates in `http://u` + c + `x@h/` against `model_endpoint_nfkc.json` (15 ranges, Python 3.13.11) | skip step 5 | yes | `EP7-skip-nfkc`: `TestModelEndpointNFKCOverEveryCodePoint` |
| EP7 | same | NFC | yes | `EP7-nfc` |
| EP7 | same | test only `/` | yes | `EP7-slash-only` |
| EP7 | same | NFKD | **no: equivalent mutant** | `EP7-nfkd` survives. Lab probe: over every code point NFKC and NFKD give the same refusal set, and the only code points whose canonical decomposition holds one of `/?#@:` are those five characters themselves, so composition never creates or consumes a delimiter and no input can tell NFKD from NFKC here. Reported, not fixed |
| EP7 | x/text vs Python's Unicode 15.1.0 | — | — | No code point differs: no `go_refuses` mark was needed (design section 14, risk 2: closed) |
| EP8 | the digest test | version left at 3 | yes | `EP8-version-3`: `TestEnrichmentRulesDigest` (digest differs; `CodeIdentity(CodeModel)` is asserted `rules:4`) |
| EP8 | same | a comment edit in `chatmodel.go` | yes | `EP8-chatmodel-comment` |
| EP8 | same | a comment edit in `visioncanonical/endpoint.go` | yes | `EP8-endpoint-comment` |

## 9.1 Verdict (U1)

Impact: `codegraph callers` `requests_model_capability`: `read_request`, `admission`; `admission`: `plan`, `judge`;
`serialize_plan_result`: `run_plan_mode` and 9 test sites; `check_verdict`: `Worker.handle`, `test_verdict_self_check`;
`not_judged`: `judge` and 6 test sites; Go `planEnvelope`: `validatePlanResult` (callers `CallPlan` and the plan
tests); `checkVerdict`: `CheckAdmitAnswer`. No Go file names `llm_extras`. Hand-written results and verdicts updated:
`goodPlan`, the three admit verdict constants, the fake admit worker (`forkrun/admit_test.go`), the outcome bases of
`test_result_shape` and `test_result_enrichment_shape`, the admit corpus and the `d3` literal. `parse mode` keeps the
blanket refusal (now `any(llm_extras(...))`) until U2.

Golden: `extras_verdict_cases.json` (29 cases, `harness/gen_extras_verdict.py`, lab runtime; the generator fails
unless plan and admit both give the case's expected values); `figure_verdict_cases.json` regenerated (each stored
result and verdict gains the two keys; every other value unchanged, checked by script). `plan_enrichment_golden.json`
stores no whole result and needs no change.

Python mutants run against a frozen snapshot of `vision_sidecar` (so the worktree could change meanwhile) with
`pymut.py`: the mutated file mounted over `/sidecar/<file>` in a throwaway lab container. "plan" =
`test_canonical_plan -k test_extras_verdict -k test_refusal_predicates`; "admit" = `test_canonical_admit -k
test_extras_verdict_cases -k test_an_unusable_id -k test_verdict_self_check`.

| Pin | Cell | Mutant | Killed | Command / evidence |
|---|---|---|---|---|
| V1 | `auto_keywords: 3`, no document id | re-append the old refusal in `admission` | yes | plan: `test_extras_verdict` V1-V3 cells |
| V1 | same | `needs_chat` returns `False` | yes | plan: V1, V2, V3 cells |
| V2 | `auto_questions: 2` only | drop the questions gate | yes | plan: V2 cell, `test_refusal_predicates` |
| V3 | fields; `built_in_metadata` only | test only `metadata` | yes | plan: `V3 built_in_metadata only` |
| V3b | toggle on, no fields; fields, toggle off | drop the fields clause; drop the toggle | yes, yes | plan: `V3b toggle on, no fields`; `V3b fields, toggle off` and two V3c cells |
| V3c | document on / dataset off; document on / dataset silent; document off / dataset on | read only the document's toggle; let the dataset's `true` override a document `false` | yes, yes | plan: `V3c document on, dataset off`; `V3c document off, dataset on` |
| V4 | document `llm_id` set | always the tenant's id | yes | plan: V4, V5 spaces, V6 cells |
| V5 | `""`, `null`, `0`, `[]`, `{}`; spaces | `is not None`; only `None`/`""` fall through (the design's "isinstance" mutant: `0`, `[]`, `{}` kept); strip | yes, yes, yes | plan: the four falsy cells; `0`, `[]`, `{}`; `spaces`. A first version of the second mutant was written equivalent to the original (`value or llm_id`) and survived; it is not counted |
| V6 | a list, a dict, `7`, `true`, with and without extras | `str()` the value; refuse regardless of extras | yes, yes | plan: the eight V6 cells |
| V6b | 512 characters, extras | bound at `>= 512` | yes | plan: V6b |
| V6c | 513 characters, extras | emit the long string | yes | plan: V6c, V6d raise `plan_result` |
| V6d | 513 characters, no extras; an admit frame of three documents | raise in the id step for a long id; emit the long string | yes, yes | admit: `test_an_unusable_id_without_extras_is_judged_in_its_frame` (second verdict `invalid`), `test_extras_verdict_cases`; emit: the frame test errors (the worker's frame ends) |
| V7 | tags alone; tags beside keywords | keep the name `llm_extras`; count tags in `needs_chat` | yes, yes | plan: both V7 cells, `test_refusal_predicates`; `V7 tag_kb_ids alone` |
| V8 | invalid beside `llm_extras: true` / a non-empty id (Python) | drop either key from the invalid rule | yes, yes | admit: `test_verdict_self_check` cells |
| V8 | the same (Go `checkVerdict`) | drop either key | yes, yes | `V8g-invalid-llm_extras`, `V8g-invalid-chat_llm_id`: `TestCheckAdmitResult` |
| V9 | missing, null, wrong type, 513 characters (Go plan and admit) | drop the key from the non-null list; drop the plan length check; drop a key from `verdictKeys`; drop the admit length check | yes x4 | `V9-nonnull-llm_extras`, `V9-plan-no-length`: `TestValidatePlanResult`; `V9-verdictkeys`: `TestCheckAdmitResult`, `TestFigureVerdictCasesAdmit`, `TestExtrasVerdictCasesAdmit`; `V9-admit-no-length`: `TestCheckAdmitResult` |
| V9 | Python `serialize_plan_result` | drop the bool check | yes | `test_extras_verdict_keys_are_checked` |
| V9b | the valid 14-key result and 9-key verdict; today's 12-key result and 7-key verdict | keep `len(m) != 12` | yes | `V9b-len12`: `TestValidatePlanResult` and the three golden plan tests |
| V10 | `extras_verdict_cases.json` both sides | Go json tag `chat_llm_ref`; Python key `chat_llm_ref` | yes, yes | `V10-go-spelling`: the plan tests; `V10-py-spelling`: plan `test_extras_verdict` errors |

Green runs: `gt.sh ./internal/visioncanonical/... ./internal/ingestion/forkrun/... ./internal/ingestion/service/...`
ok; lab `test_canonical_plan` (51 tests OK), `test_canonical_admit` (16 OK), `test_canonical` (74 OK, 1 skipped).

## 9.2 Parse guard and slot (U2)

Impact: `read_request` callers: `main` and test sites; `load_chunk_service`: `compute` plus four direct test calls
(`test_canonical.py` x2, `test_canonical_index_language.py`, `test_canonical_figure.py`; all build from `fixture()`,
which gains `chat_model_config: None`); `install_figure_adapters`: `load_chunk_service`; `install_model_construction`:
five callers, not changed (parse mode now calls it once through `install_model_construction_once`);
`_read_chat_config`: `read_index_request` (its field checks moved into `check_chat_config`, its guard and ref rule
kept); `chat_model_lookup`: unchanged, now also installed on `chunk_post_processor`; `image_endpoint`: `main`.

Host mutants: the worktree file mutated and restored (`hostmut.py`), `pytest vision_sidecar/test_canonical.py -k`.
Lab mutants: `pymut.py` on the frozen snapshot `snap_u2`.

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| G1 | each gate in turn, a document-level id, with the effective slot | drop the metadata gate from `needs_chat` | yes | `test_llm_extras_follow_the_forks_gates` (metadata fields, built-in only) |
| G2 | extras task, no slot | drop the guard | yes | `test_extras_inputs_guard` |
| G3 | no extras, a slot | one-sided guard | yes | same |
| G4 | document id set, slot ref the tenant's; a list id; a 513-character id | compare `ref` with `task.llm_id` | yes | same (`chat_model_ref` cells) |
| G5 | tags with and without a slot | remove the tag check; check tags after the slot guard | yes, yes | `test_tag_sets_stay_refused` |
| G5b | tags beside keywords, a valid slot | remove the tag check | yes | same |
| G6 | `api_key`, `api_key_payload`, `id`, type, mode, `max_tokens` null | skip the field check | yes | `test_chat_slot_fields` |
| S1 | each request of `go_parse_request_extras.json` | (Go side spelling) | yes | `test_go_extras_requests`; Go: `S2-drop-key` |
| S2 | the same file, byte-equal and `ValidateRequest` | drop the key from `requestFields` | yes | `S2-drop-key`: `TestGoParseRequestExtrasGolden` and five extras tests |
| S3 | key missing, unknown nested key, id, type, required key missing, `max_tokens` null, mode, not an object | decode without the raw-key check (`validSlotField`'s required/unknown/`max_tokens` checks removed) | yes | `S3-no-raw-key-check`: `TestRequestChatSlot` (`required key missing`, `max_tokens null`; the unknown nested key is also refused by the struct decode's `DisallowUnknownFields`) |
| S4 | the index chat tests | the index reader calls the extras guard | yes | lab `test_canonical_index_chat` (58 tests, errors in the cache-adapter tests). Green on `snap_u2`: 58 OK |
| S5 | stub mode, a key file at the chat key path | read the key in stub mode | yes | `S5-key-in-stub` on `snap_final`: `test_a3_c1_e1_s5...` (the first run did not apply: its text occurs twice) |
| S6 | cloud mode, no key file / empty file | fall back to the placeholder | yes | `test_cloud_slot_needs_its_key_before_any_work` |

## 9.3 Adapters and the effective id (U2)

All lab, `test_canonical_extras.py` (12 tests OK in the lab runtime, 443 s).

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| A1 | the exact triple; another tenant, type, ref | answer every ref | yes | `test_a1_lookup_answers_exactly_the_slot` |
| A2 | factory without a chat class | remove the construction wrapper | yes | `test_a2_l1b_no_chat_class` |
| A3 | keywords against the local stub; endpoint not admitted | admit no chat endpoint in `main` | yes, yes | `test_a3_c1_e1_s5...`; "admit any endpoint" (the audit hook admits every resolve and connect; overlay on a snapshot): `test_a3_endpoint_not_admitted` fails (the parse completes, exit 0). The not-admitted cell ends `runtime_failure:BaseExceptionGroup:anyio._backends._asyncio`, not `side_effect_denied` (deviation, see below) |
| A4 | figures and extras: both slots | install model construction from both installers | yes | `test_a4_both_slots_build` (the second install raises, as section 5.1 read) |
| A5 | `chunk_post_processor` from outside the vendor tree | leave it out of the origin list | yes | `test_a5_chunk_post_processor_origin` |
| B1 | document `llm_id` set | drop the overwrite in `build` | yes | `test_b1_document_llm_id` |
| C1 | keywords with no Redis | leave `cpp.get_llm_cache` unpatched | yes, by A1 only | killed by A1's identity assertion (`cache_replaced`). The keywords parse itself completed with the cache unpatched: section 2.5's "read, not executed: the first cache read ends the parse with side_effect_denied" did not reproduce (the unpatched read misses). D6 stands; reported |
| C2 | two identical chunks | memoise in the adapter | no: equivalent | the memoising adapter survives: every chunk task reads the cache before any task awaits, so both identical chunks miss and both ask. This executes D6's INFERRED claim ("within one range the fork's cache cannot remove a request"). Reported |
| E1 | four chunks, replies per chunk and extra | (script) | — | `test_a3_c1_e1_s5_keywords_and_questions_per_chunk`: each chunk its own keywords and questions |

## 9.4 Metadata (U3, U4)

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| M1 | the outline writer | record through the extras view | yes | host `test_metadata_capture_records_each_writer` |
| M2 | `merge_extracted_metadata` | leave it out (deny) | yes | same |
| M3 | all three writers, the fork's real `build_chunks` | bind `cpp.DocMetadataService` to the real service | yes | `test_m3_three_writers_in_fork_order` |
| M4 | the same writer twice | append without the check | yes | host, the three `metadata_conflict` cells |
| M5 | foreign document; non-dict meta / schema; another method | drop the scope check; drop the shape check | yes, yes | host |
| M6 | not an array, empty, 4, repeated, out of order, schema on outline, none on extracted, unknown key, old key | accept any array; keep reading `document_metadata` | yes, yes | `TestResultRejections` |
| M7 | `metadata_writes_cases.json` (28 cases, C1-C10 included) | outline rule for extracted; no split; no enum check; reverse order | yes x4 | `TestReplayMetadataMatchesTheFork` |
| M8 | no writes; a read error | write without writes; write on a read error | yes, yes | `TestReplayForkMetadataWritesOnlyWhatItRead` |
| M9 | built-in write; pipeline result | `AutoMetadataEnabled` in `forkPipelineResult` | yes | `TestForkRunOutlineReachesDocumentMetadata` |
| M10 | stored float64/int64/bool/str/list/map against enums | Go `==`; unconverted values to `pyvalue.Equal`; `int64` through `float64` | yes x3 | `TestReplayMetadataMatchesTheFork`, `TestPyEqualAndPyStrOverBothForms` |
| M10b, M11 | `1`, `1.0`, a 30-digit integer in a write | decode without `UseNumber` | yes | `TestReplayKeepsNumberSpelling` and three more |
| M12 | `go_parse_result_metadata.json`; the outline golden | Python key spelling; Go json tag spelling | yes, yes | host `test_result_carries_metadata_writes...`; `TestGoParseResultMetadataGolden`, `TestRunnerIndexesEachRangeAndFoldsMetadata` |
| M13 | key-order dict pair; identical dicts; `[1, "1", 1.0, true]` | sorted dict keys; Go-type dedupe | yes, yes | `TestReplayMetadataMatchesTheFork` |
| M14 | replay then the setter's split | skip the final conversion; the setter's split inside the replay; the generator's limit transformation | yes x3 | `TestReplayThenTheSettersSplit`; the second is killed by the RC-397 cell, not by M13's dict pair: inside the replay the dict items are ordered `*pyvalue.Dict`, which `PythonStr` renders with `%v`, so the pair is not collapsed there; lab `MergeGoldenTests` fails with the RC-395 transformation removed |

### Review F1 (astra, round 1): enums that are no list

Golden: ten `F1 ...` cases in `metadata_writes_cases.json` (`gen_metadata_writes.py`, lab runtime; the old 28 cases
unchanged), each a stored value under a property whose `enum` is a str, a dict or a number. The fork's record, or
`fork_error: TypeError` where its write raises: str enum with a substring (kept), a non-substring (dropped), a list
(`["CM"]`), a number (TypeError); dict enum with a key (kept), a non-key (dropped), a number (dropped), a list of keys
(`["a"]`), a list holding a list (TypeError); a number enum (TypeError). `TestReplayMetadataMatchesTheFork` requires
the replay's error exactly for the `fork_error` cases.

Sol review of the fix (`review_t2_fix_sol.md`), F3: eight more `F3 ...` cases from the fork: `""` against a str
enum (kept); null and bool against a str enum (TypeError); null and bool against a dict enum (dropped); a dict
against a dict enum (TypeError); a truthy bool enum (TypeError); an empty list under a number enum (dropped, no
error). The replay matched all of them without a code change; the refusal count is now 7. `gt.sh
./internal/ingestion/forkrun/...` ok.

| Branch of `pyIn` | Mutant | Killed | Failing cell |
|---|---|---|---|
| str: substring | equality | yes | `F1 str enum, a substring value`, `... a list value` |
| str: non-str item raises | not in | yes | `F1 str enum, a number value` |
| dict: str key | never in | yes | `F1 dict enum, a key value`, `... a list of keys` |
| dict: unhashable item raises | not in | yes | `F1 dict enum, a list holding a list` |
| dict: other item not in | raises | yes | `F1 dict enum, a number value` |
| any other enum raises | not in | yes | `F1 number enum` |
| (the old rule: refuse every non-list enum) | | yes | the seven non-raising F1 cells |

Commands: `gt.sh -run TestReplayMetadataMatchesTheFork ./internal/ingestion/forkrun/` per mutant; `gt.sh
./internal/ingestion/forkrun/...` ok; lab `test_canonical_extras` (with the golden's regeneration test): 20 OK.
Binary rebuilt into `build-u2adm/bin-p-parsers-t2`: Ubuntu LLD 20.1.8, sha256
`2da35f01aa34ffd29ef4430041c8f27d6e5fa0ec4f537fd522a1cbdec4320bc0`; `--ingestor`, `--api`, `--admin` print usage.

## 9.5 Error layers (U2, U3, U5)

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| L1a | no row, disabled, no capability | send null and go on | yes | `L1a-null-and-go-on`: `TestExtrasModelRefusalsComeBeforeThePurge` (run before the purge; re-parse refusal text) |
| L1b | = A2 | | yes | see A2 |
| L2a | 500 on one chunk's keywords, one retry | (script) | — | green: the chunk has no field, the stub saw 2 requests for it |
| L2b | closed schema, 500 everywhere, built-in configured | record an empty extracted write | yes | `test_l2b...` |
| L2c | open schema, 500 everywhere | drop the `error` key in the capture | yes | `test_l2c...`. The write equals what the vendored `enforce_metadata_schema` permits of the client's actual text, recorded in the child |
| L2d | open schema, the connection closed | record an empty extracted write | yes | `test_l2d...` |
| L3a | empty keywords / questions replies | a lab adapter that fills an empty answer | yes | `L3a-adapter-fills-empty` on `snap_final`: `test_l3a...`. The first mutant (a vendored copy) was refused by the vendor integrity check (`runtime_failure:ValueError:vendor_tool`), so it is no kill; L3a pins fork behaviour, and the lab-side mutant runs on `snap_final` |
| L3b | `not json`, `{}`, undeclared key and enum violation | fixed cache answer; drop a permitted key | yes, yes | `test_l3b...` |
| L4 | a redirect to a host not admitted while a sibling is held open | catch the denial in `compute` | yes | green: exit 1 after 36 s, the held connection closed; code `runtime_failure:BaseExceptionGroup:...` (see deviations) |
| L5 | an ordinary exception in a chunk task | swallow it in `compute` | yes | green: `runtime_failure:RuntimeError:...` |

## 9.6 Go wiring (U5)

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| W1 | verdict id differs from the tenant's | pass `in.Defaults.LLMID` | yes | `TestExtrasResolveTheVerdictsID`, golden |
| W2 | verdict false | resolve always | yes | `TestExtrasVerdictFalseSendsNoModel`, golden |
| W3 | another ref; a non-chat type | drop the check | yes | `TestExtrasModelRefusalsComeBeforeThePurge` |
| W4 | stub, cloud, padded / long / bracket base, 513-character names | skip `ChatEndpoint`; skip `slotCheck` | yes, yes | `TestExtrasSlotRuleBeforeThePurge` |
| W5 | a rebuilt request | no slot in `build` | yes | `TestExtrasRebuiltRequestCarriesTheSlot` (rerun alone after a nil-slot panic in another test hid it) |
| W6 | cloud with and without the key; stub | check only `plan.TOC` | yes | `TestExtrasCloudModeNeedsTheChatKeyBeforeThePurge` |
| W7 | `PrepareEnrich`, `VisualGraphInput` | extras from a stale verdict | yes | `TestExtrasOtherAdmitModelsCallersNeverResolveIt` |
| W8 | a TOC and extras with different ids | share one config | yes | `TestExtrasAndTOCResolveTheirOwnIDs` |
| W9 | the four chunk keys | a payload or chunk key allow-list in each reader | yes x3 | Go result reader: `TestResultAdmitsTheExtrasChunkKeys`; gateway `checkUpsert`: `TestGatewayAdmitsTheExtrasPayloadKeys` (`W9-gateway-allowlist`); host `read_index_request`: `ExtrasChunkKeysTests` (`W9-index-allowlist`) |

## U6 chat stub (10.2)

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| U6-a | list `contains`: all must occur; a string unchanged | any-of | yes | host `test_chat_stub` `test_script_all_of_match` (36 tests OK) |
| U6-b | `[]`, `["a", ""]`, `["a", 1]`, `[["a"]]` refused at begin | accept an empty list | yes | `test_a_malformed_script_is_refused_at_begin` |

## U7w web (section 6, guard 2)

Tooling: `web/node_modules` linked to `ragflow-go-lab/web/deps-dd5208c0/node_modules` (lockfile md5 `dd5208c0`, the
link is git-ignored). Jest on the three changed tests: 3 suites, 31 tests passed. `npx tsc --noEmit`: 61 errors, none in
a touched file (baseline 61 on 2026-11-19, 66 per the brief). `npx oxfmt --check` on the 20 changed files: clean
after formatting `save-body.test.tsx`.

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| U7w-a | `refusesTagKb`: a tag list refused; empty, undefined, null not | `refusesTagKb` returns false | yes | `run-refusals.test.ts` (1 failed of 7). A first form of the mutant (`false && ...` inside the ternary) was a no-op by operator precedence and is not counted |
| U7w-b | the chunk-method dialog with `auto_keywords: 3` shows no refusal note | (the removed note) | — | `document-dialogs.test.tsx` |
| U7w-c | a missed site | (the code union, the removed component) | — | `tsc`: no error in the touched files |

## U9 TOC uses the effective id (operator 2026-12-03)

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| U9-a | document id differs from the tenant's: the TOC and the extras resolve the same model | the TOC resolves the tenant's id | yes | `U9-toc-tenant-id`: `TestExtrasAndTOCResolveTheEffectiveID` (W8 as U9 changed it) |
| U9-b | the index slot's ref is the effective id; a mismatch is `chat_model_ref` before any work | compare with the task's `llm_id` | yes | host `TocEffectiveIdTests.test_the_slot_is_the_effective_id` |
| U9-c | index mode overwrites the task's `llm_id` with the effective id in place before the fork's steps (as `task_handler.py:996`), so the TOC step's lookup answers | drop the overwrite | yes | host `TocFlowTests.test_the_toc_resolves_the_documents_effective_id` (`U9-index-no-overwrite`) |

A first form gave index mode's context a copy of the task (`index_task`); the final-state lab run caught it: two
`test_canonical_index_vision` tests pin that the fork's vision step receives the request's own task object
(`IndexFlowTests.test_vision_step_runs_after_the_text_insert_with_the_same_objects`,
`test_epub_vision_follows_the_adaptive_scope_flag`). The fix overwrites in place, as the fork does; the reader uses
the pure `effective_llm_id`. Both U9 mutants were rerun on the fixed form and killed.

`admitModels` lost its `llmID` parameter (the TOC reads the verdict's id); four hand-built TOC plans and one admit
verdict in the tests gained `ChatLLMID` (a real plan always carries it). The enrichment digest was re-recorded for the
`enrich.go` call site (no outcome change; version stays 4). Lab TOC modules on the final state: final batch (below).

## U12 extras failure count (operator 2026-12-03; deviation X8)

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| U12-0 | no call failed | count every call | yes | lab `test_a3_c1_e1_s5...` asserts `{0, 0, 0}`; final batch |
| U12-some | one chunk's keywords fail | never count | yes | lab `test_l2a...` asserts `keywords 1`; final batch |
| U12-all | every keywords call fails; every metadata call fails (L2b) | never count | yes | lab `test_u12_every_call_failed...` (`keywords 4`, no chunk has keywords, exit 0); `test_l2b...` (`metadata 4`) |
| U12-wire | `go_parse_result_extras.json` (none, some, all failed) | Python key spelling; no shape check; Go range check off | yes x3 | host `test_result_carries_the_extras_failure_count`; `TestResultExtrasFailures` |
| U12-note | the step note: none (no note), some, all; a run's two ranges | no note; name the zero counts | yes, yes | `TestGoParseResultExtrasGolden`, `TestExtrasFailureNoteReachesTheStep` |

## U8 preparation (harness only; nothing run against the lab stack)

| Pin | Cell | Mutant | Killed | Evidence |
|---|---|---|---|---|
| F-O3b | `meta_fields.update_time` ignored: equal; not ignored: differ; `meta_fields.author` differs either way | a dotted path drops the whole top-level key | yes | host `OracleCompareTests.test_nested_ignore` |
| F-FIX | fit export with the self-check: no failure | marker count `!= 1` relaxed to `== 0` | yes | `OracleFitnessTests` (`FFIX-no-marker-count`); command for all rows: `HOSTMUT_FILE=vision_sidecar/test_canonical_extras.py ./hostmut.py <name> harness/oracle_fitness.py ... -- OracleFitness` |
| F-FIX bite | two markers on one page fail (a chunk with 2 markers; a marker in two chunks) | the same mutant | yes | `test_fix_bites_on_two_markers_on_one_page` |
| F-FIX | a window with one chunk fails | window minimum 2 relaxed to 1 | yes | `FFIX-no-window-size` |
| F-FIX | the page assignment that does not reproduce the fork recording stops the check | self-check removed | yes | `FFIX-no-self-check` |
| F-FIX | a lab point whose page is in no window fails (never silently skipped) | unassigned points ignored | yes | `FFIX-drop-unassigned` (`test_fix_fails_a_chunk_in_no_window`) |
| F-O3a | the export holds `ragflow_doc_meta_<tenant>` with exactly the document's point | missing collection accepted | yes | `FO3a-missing-ok` |
| F-O3a bite | an export made with the old filter (before `c3a3214e6`: the doc-meta collection left out of the lab export) fails | the same mutant | yes | `test_o3a_and_its_bite` |
| F-O3a | two points in the collection fail | membership instead of exact list | yes | `FO3a-no-count` |
| F-O3a | the collection passed to `--ignore-collections` fails | ignore check removed | yes | `FO3a-ignore-ok` |
| O2 seed | `oracle_run.seed` creates a `chat2` model row under the chat block's provider and instance; a `chat2` without `chat` exits | — | not built | no host test: `seed` needs the oracle's MySQL (it runs only inside `oracle.sh`); exercised by O2 on 2026-12-04 (`oracle_t2/runs/o2/`) |

Runs O1 to O4b: `oracle_t2/cases.py <case> [--form long|delimiter] [--chat2-llm-id ...]` prints each run's parser
config (both sides), stub script (one keyword, question and, for O3/O4b, metadata reply per page, matched by the
template phrase plus the page's marker) and failure rule (O4: page 5's keyword reply; O4b: page 5's metadata reply,
open schema). All five validate against `chat_stub.valid_replies`/`valid_fail` in both forms; the template phrases
occur in `keyword_prompt.md`, `question_prompt.md`, `meta_data.md`. The run procedure is T1's
(`oracle_t1/scripts/labcase.sh`, `oraclecase.sh`, `cmp.sh`) with `cases.py`'s config and spec, `oracle_fitness.py fix`
on each side (the lab with `--self-check <fork export>`) and `oracle_fitness.py o3a` before every compare.

**Fixture: FAILED unit after probe 4 (rule 5 reached, no run could start); FIT after probe 5, below.** `oracle_t2/make_t2_pdf.py`, probed in a throwaway lab
container through `canonical.py` (DeepDOC, the fork's own parse; no stack touched):

| Probe | Form, budget | Result |
|---|---|---|
| 1 | long, 18 clauses of prose per page, 128 | pages 8-12 split into several chunks without a marker, a lone `.` chunk |
| 2 | delimiter `` `@@T2@@` ``, 8 clauses | the same splits (custom mode never joins DeepDOC boxes) |
| 3 | long, 3 clauses, 32 | every page split: the first line (ending in the marker's `.`) its own box, or a detached `.` |
| 4 | one comma-joined run without sentence ends (source-backed: `pdf_parser.py:1229-1232` never joins an English line ending in `.!?`), 32 | long: 14 of 16 pages one chunk with one marker; pages 9 and 10 add a lone `,` chunk (x 541-557, the line's right margin). Delimiter: one marker chunk per page plus two `,`-sized chunks with no page |
| 5 (2026-12-04) | no punctuation at all, clauses joined by `and`, 3 observations, 32; long `"\n"` and delimiter `` `@@T2@@` `` | both forms, both windows: window (0, 12] 12 chunks, window (12, 14] 2 chunks; every chunk on its own page with exactly its page's marker; no other chunk |

Hypothesis of probe 5 confirmed: a lone punctuation glyph at the right margin was detached as its own box, and a
block with no punctuation leaves nothing to detach. **Fixture: FIT in substance** (the probe output meets every
F-FIX rule). The runs use the `long` form, design 10.3's primary input (the delimiter form was the fallback for
unstable long pages). The formal F-FIX (`oracle_fitness.py fix`, with the lab's `--self-check`) still runs on each
side's export of every case before its compare. Probe: `canonical.py` in a throwaway lab container (network none,
main checkout's sidecar read-only), the generator committed with this row.

**U8 run (2026-12-04): done, record `oracle_t2/README.md`.** O1, O2 and O4 EQUAL; O3 and O4b EQUAL except the order
of a doc-meta list, which two fork runs on identical inputs do not reproduce either (control `oracle_t2/runs/o3r/`;
register RC-410); every compare exits 0 with one named exclusion (`compare_narrow.json`). Formal F-FIX passed on
every export of both sides, F-O3a on O3 and O4b. Five script bites bite, an O4b substitute (page 6's metadata failed
on the lab side) included; the O2 and O4b code-edit bites were not run. O4b departs from design 10.4: the fork's schema enforcement refuses the
`**ERROR**` answer, so neither side stores an `error` key. Pin gaps closed by the runs: the O2 seed's `chat2` branch
(exercised by O2: the oracle's request bodies name `t2-chat2`, equal digest), and `cases.py`'s phrase matching
against the real prompts (every reply hit, 0 misses, on every run).

## Verification at the final state

- Go, `gt.sh ./internal/visioncanonical/... ./internal/ingestion/forkrun/... ./internal/ingestion/service/...
  ./internal/forkquery/route/... ./internal/forkeval/abstain/... ./internal/ingestion/forkindex/... ./internal/dao/...`:
  all ok.
- Go, compile-only over every tag (`-tags cgo,static,integration,manual,e2e,linux -run XXX_none`) of
  `visioncanonical`, `ingestion`, `forkquery`, `forkeval`, `dao`, `service`: 51 packages ok; one failure,
  `internal/ingestion/task/pipeline_e2e_test.go:75,99` (`NewEngine` arguments), pre-existing: neither
  `internal/ingestion/task` nor `internal/engine` changed in T2.
- `TestAdmitPoolThroughTheRealWorker` (integration; the real admission worker against plan mode), test binary
  built with `-tags cgo,static,integration -c`, run in a throwaway lab app container with the worktree's
  `vision_sidecar` at `/sidecar` (read-only) and the 30-page fixture: PASS (66.75 s).
- `bash build.sh --go` offline into `build-u2adm/bin-p-parsers-t2`: ok; linker `Ubuntu LLD 20.1.8`
  (`readelf -p .comment`); `ragflow_server` sha256 `9699ff441fed02c4...`. Help: `--ingestor`, `--api`, `--admin`
  print their usage (exit 1, the intended help exit); `--fork-abstain --help` answers its argument error
  (`must be export or ab`).
- Host: `pytest vision_sidecar/test_canonical.py vision_sidecar/test_vendor.py`: 130 passed, 8 skipped;
  `test_chat_stub`: 36 OK; the U9 and F-O3b host tests pass. `vendor_tool.py verify`: verified (1386 files); no
  bytecode in the worktree. `pyright --project vision_sidecar/pyrightconfig.lab.json`: 6 errors, all pre-existing
  unresolved imports in untouched files (`tools/golabinfra/probe.py`, docling in `canonical_bootstrap.py`,
  `w2a_step0.py`, pypdf in `test_canonical_plan.py`).
- Web: Jest over both `fork-profile` directories: 19 suites, 197 tests passed.
- Lab modules on `snap_u2` (after U2): `test_canonical` 78 OK, `test_canonical_figure` 13 OK,
  `test_canonical_index_language` 13 OK, `test_canonical_index_chat` 58 OK, `test_canonical_index_toc` 35 OK,
  `test_canonical_index` 31 OK, `test_canonical_index_vision` 72 OK.
- Lab modules on the final state (`snap_final`, before the U9 in-place fix): `test_canonical_extras` 20 OK,
  `test_canonical_index_toc` 36 OK, `test_canonical_index_chat` 58 OK, `test_canonical_index` 33 OK,
  `test_canonical_plan` 51 OK, `test_canonical_admit` 16 OK, `test_canonical` 80 OK (1 skipped), `test_chat_stub`
  36 OK, `test_canonical_figure` 13 OK, `test_canonical_index_language` 13 OK, `test_canonical_index_vision` 2
  failures (the U9 copy, fixed above). After the fix, on the worktree: `test_canonical_index_vision` 72 OK,
  `test_canonical_index_toc` 36 OK.

## Design 14 #13: the lab's doc-meta collection against the fork's (2026-12-03, read only)

One read of the lab's `qdrant-go` by its container IP (`172.20.0.2:6333`, from `docker inspect`; not localhost):
`GET /collections`, `GET /collections/ragflow_doc_meta_18ae692a25c011f0b40b0242ac140007`, and two
`POST .../points/scroll` reads (limit 2 with vectors; limit 35 with `id`, `kb_id`). Nothing was written.

| Property | Lab (`internal/engine/qdrant/docengine.go:690-728`, observed) | Fork (`vendor/rag/utils/qdrant_conn.py`, `doc_metadata_service.py:444-456`) |
|---|---|---|
| Collection | `ragflow_doc_meta_<tenant>` | `METADATA_INDEX_PREFIX = "ragflow_doc_meta_"` + tenant |
| Point id | the document id read as a UUID (all 35 points: `str(UUID(payload.id)) == point id`) | `UUID(external_id)` kept when it parses (a 32-hex document id does), else `uuid5("ragflow:" + id)` (`:205-216`) |
| Vector | named `dense`, size 1, cosine, zero vector | `_named_vectors_config(METADATA_VECTOR_SIZE = 1)`, `_metadata_vector()` zeros |
| Payload | `id`, `kb_id`, `meta_fields` | `id`, `kb_id`, `meta_fields` (split values) |

Finding: the layouts are the same by design. `oracle_compare` matches points by id and needs no mapping; the only
expected difference is `meta_fields.update_time`'s value, which the nested ignore (F-O3b) covers. The lab export
filters this collection on payload `id` (`c3a3214e6`).

## Deviations and open items (running list)

- U2 (A3, L4): a denial of the async chat client's connect leaves the parse as
  `runtime_failure:BaseExceptionGroup:anyio._backends._asyncio`, not `side_effect_denied` (the design marked it INFERRED
  and left the decision to the unit). `failure_code` is shared by every mode and is not changed; Go's `boundaryCode`
  admits a `runtime_failure:*` code like any other, and the document fails either way.
- U2: the Go wire half of section 4.2 (`Request.ChatModelConfig`, `ValidateRequest`'s nine keys, S3) landed in U2's
  commit, not U5's, so that each commit's Python reader and the Go-written golden `go_parse_request_image.json`
  agree. U5 sets the slot.
- U3: `go_parse_result_metadata.json` is written by a host test (`T2_UPDATE_GOLDEN=1`), not a lab test: it runs only
  `serialize_result` over the capture, no fork code.
- U3: L4's design text expected `side_effect_denied`; see the first item.
- §14 risk 17: L4 executed (no hang, 36 s), A4 executed (one construction install), C1: an unpatched cache read
  was not observed to end the parse; A1 pins the installed functions by identity instead.
- §14 risk 18: settled under U11 above.
- U4 (narrowed after review F1, `review_t2_code_astra.md`): the replay follows Python's `value in allowed` for an enum
  of any type: a list by `==`, a str by substring (a str item), a dict by key (a str item; a list or dict item is
  unhashable). It returns an error, and nothing is written, exactly where the fork's `enforce_declared_keys` raises:
  TypeError for a non-str value (null and bool included) against a str enum, for a list or dict item against a
  dict enum, and against a truthy number or bool enum (only when the value is checked: an empty list value checks
  no item and raises nothing); AttributeError for a truthy property that is no dict (such as `5`, at
  `prop.get("items")`). A `null` property is no error: it takes the undeclared-key branch. **What the fork does then** (read in source):
  `merge_extracted_metadata` (`doc_metadata_service.py:552-566`) calls `enforce_declared_keys` with no handler, and
  `generate_metadata` calls it at `chunk_post_processor.py:279` with none either, so the exception leaves
  `build_chunks` and the range's task fails (`task_handler.py:966-976` re-raises): the document fails. **The lab
  differs:** the parse records the write and succeeds; the replay runs after the run, so its error writes nothing,
  is logged (`replayForkMetadata`'s warning), and the document ends DONE without the metadata. The cases need a
  stored value of the raising type under such an enum (a fresh answer of that type already fails the parse in the
  sidecar, in the fork's own `enforce_metadata_schema` at `chunk_post_processor.py:261`, which matches the fork).
  Recorded, not fixed (outside the review's scope).

## 9.8 Joined-tenant rule (U11)

Impact: `codegraph callers` of `ChatModelResolver.byID`: `ChatConfig`, `imageByID`, `Image2TextConfig`; `impact
--depth 2`: 17 symbols (`ImageDefaultConfig`, the resolver tests, `service/fork_document.go` `ChatConfig` /
`Image2TextConfig`, abstain `Image2TextConfig`). `IsJoinedTenant` callers: `KbDAO.AccessibleE`,
`route.DBStore.JoinedTenant`, `TestUserTenantDAO_IsJoinedTenant`; not changed. `enrichmentRulesVersion` stays 4 (D1);
the digest is re-recorded because `chatmodel.go` is in the set.

Goldens: `gen_chat_resolution.py`'s rows gain `user_tenants` and `tenants`; its stand-in for
`get_joined_tenants_by_user_id` applies the fork query's four conditions. Each of the three files gains five cases
(R2 joined; R4 status 0, role owner, tenant disabled, the row the other way round); the 116 old cases are unchanged
apart from the two empty row lists (checked by script). `image2text_resolution_cases.json` had no Python
regeneration test; one was added beside the other two (`test_image2text_resolution_oracle_fixture_is_current`).
The Go test database migrates `entity.Tenant`; `seedChat` creates the membership rows.

| Pin | Cell | Mutant | Killed | Command / evidence |
|---|---|---|---|---|
| R1 | own provider (`by id`, `R2 by id: vision bit`, the lane's defaults) | require a membership row always | yes | `R1-membership-always`: `TestChatModelResolverMatchesTheFork`, `TestImage2TextConfigMatchesTheFork`, `TestImageDefaultConfigMatchesTheFork` |
| R2 | joined tenant's provider, each lane (image default: the id step wins with the foreign base) | keep today's refusal of every foreign provider | yes | `R2-refuse-every-foreign`: the three tests and `TestJoinedTenantReadErrorIsAStoreError` |
| R3 | foreign provider, no membership (existing cases) | accept every foreign provider | yes | `R3-accept-every-foreign`: the three tests |
| R4 | status 0 | drop the status test (in `dao.IsJoinedTenant`) | yes | `R4-drop-status`: the three tests |
| R4 | role owner | drop the role test | yes | `R4-drop-role` |
| R4 | tenant disabled | drop the tenant-status test (= a query without the `tenant` join's condition) | yes | `R4-drop-tenant-status` |
| R4 | the row the other way round | swap the two arguments (R6) | yes | `R6-swap-args`: the three tests and `TestJoinedTenantReadErrorIsAStoreError` |
| R5 | the `tenant` table dropped after seeding, each of the three lanes | wrap the read error as the fork's "foreign" `LookupError` | yes | `R5-read-error-as-foreign`: `TestJoinedTenantReadErrorIsAStoreError` |
| R6 | argument order | swap | yes | see R4 last row |
| (Python) | the three regeneration tests | the stand-in without its role condition | yes | lab `-k resolution_oracle_fixture_is_current test_canonical_index_chat` with the mutated generator mounted: 3 failures; green on the real one (3 OK) |

Commands: `gt.sh -run 'TestChatModelResolverMatchesTheFork|TestImage2TextConfigMatchesTheFork|TestImageDefaultConfigMatchesTheFork|TestJoinedTenantReadErrorIsAStoreError' ./internal/ingestion/forkrun/`
per mutant (narrow, so the digest test cannot count as a kill); full runs: `gt.sh ./internal/ingestion/forkrun/...
./internal/ingestion/service/... ./internal/forkeval/abstain/... ./internal/dao/...` all ok; lab
`test_canonical_index_chat` 57 tests OK (before the added test), the three regeneration tests OK after.

Design section 14, risk 18 (checked here): the longest reference a model row can resolve is
`model_name@instance@provider`, at most 128 + 1 + 128 + 1 + 128 = 386 characters (`tenant_model.model_name`,
`tenant_model_instance.instance_name`, `tenant_model_provider.provider_name`, all `max_length=128` in the vendored
`db_models.py` and `size:128` in Go); a legacy `llm_name@llm_factory` at most 257; an id 32. So no row can be named
by an id over 512 characters, and V6c's refusal never refuses a resolvable model.
