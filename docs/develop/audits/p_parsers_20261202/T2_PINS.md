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

TODO: G1, G2, G3, G4, G5, G5b, G6, S1, S2, S3, S4, S5, S6.

## 9.3 Adapters and the effective id (U2)

TODO: A1, A2, A3, A4, A5, B1, C1, C2, E1.

## 9.4 Metadata (U3, U4)

TODO: M1 to M14.

## 9.5 Error layers (U2, U5)

TODO: L1a, L1b, L2a, L2b, L2c, L2d, L3a, L3b, L4, L5.

## 9.6 Go wiring (U5)

TODO: W1 to W9.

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
