# Slice S5 (lane model resolver, chat-stub adjudication rule, plan refusal removal): impact, shapes, mutations

Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment` (from `1f8d3db00`). Implements design r2 §0
rows `forkrun.Models`/`ChatModelResolver`, G1 (refusal removal), §2 Q6 "Scripted responses", pins P37 and P43 (P41/P42
re-run through the stub). Go tests: `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision bash
docker/go-lab-test.sh <pkgs>`; sidecar host tests `python3 -B -m unittest <named file>`; lab-image tier with the
worktree mounted read-only over `/sidecar` (command of `s3_mutation_log.md`).

## Impact checked (before any edit)

CodeGraph CLI in the worktree (`codegraph sync` first), 2026-11-01:

- `forkModels.Image2TextConfig` (`service/fork_document.go:155`) and `errNoImage2TextResolver` (`:151`, one
  reference, the method): the method is reached only through the interface `forkrun.Models.Image2TextConfig`
  (`runner.go:157`), whose one caller is `Runner.Enrich` (`enrich.go:120`). `forkModels` is built only by
  `NewForkModels` (`:129`) ← `newForkRunner` (`:115`, ingestor) and `startForkAdmission` (`server/api/fork_admission.go:58`,
  API: admission never calls `Image2TextConfig`). Implementers of the interface (CodeGraph 9 definitions, grep
  `func (.*) Image2TextConfig` the same 8 methods + the interface): `fakeModels` (`forkrun/runner_test.go:240`),
  `recordModels` (`record_manual_test.go:156`, manual), `labModels` (`vision_replay_manual_test.go:226`, manual; the
  replay runs no enrichment, left as is), `batchModels` (`service/fork_admission_test.go:215`), `redeliveryModels`
  (`service/fork_redelivery_test.go:100`), `parseModels` (`service/chunk/chunk_reparse_test.go:53`), `reparseModels`
  (`service/document/document_reparse_test.go:191`). None changes: the interface signature stays.
- `ChatModelResolver.byID` (`chatmodel.go:84`) ← `ChatModelResolver.ChatConfig` (`:76`) only. `ChatConfig` ←
  `forkModels.ChatConfig` (`fork_document.go:145`), `labModels.ChatConfig` (manual), five tests in
  `chatmodel_test.go` (the fork oracle `TestChatModelResolverMatchesTheFork` over
  `testdata/chat_resolution_cases.json`, 52 cases incl. "by id, image2text-only (no fallback by id)"). The
  `fromProviderInstance` path (chat → image2text fallback) is not touched. `chatConfig` (builder) ← `byID`,
  `fromProviderInstance`; it gains the model type as a parameter (chat for both existing callers).
- `ChatEndpoint` ← `admitModels` (`runner.go:479`), `Runner.Enrich` (`enrich.go:127`), one test: unchanged; the lane's
  mode is applied once there (see the shape table, cells E1/E2).
- `canonical_plan.admission` ← `plan` (`canonical_plan.py:480`), `canonical_admit.judge` (`canonical_admit.py:95`):
  both readers drop the refusal together (plan mode and the re-parse admission give one verdict). Go readers of the
  plan's `refused`: `Runner.Run` (`runner.go:264`, any refusal fails the run), `admitResources` (`admit.go:286`, any
  refusal refuses the re-parse), `Backfill` re-plan (`enrichment.go:728`, any refusal queues nothing). None names
  `artifact_enrichment`; each gates on "any refusal", so with the refusal gone an enrichment-enabled document parses,
  is admitted and its backfill is queued (the S4 enqueue pins already use plans with `Refused: []`:
  `fork_redelivery_test.go:44`, `enrichment_test.go:543`; the backfill's refusal cell uses `artifact_heading_prefix`,
  `enrichment_test.go:604`). `validEnrichment` (`plan.go:216`, ← `validatePlanResult`) reads only
  `artifact_enrichment_vlm_model`: unchanged.
- `chat_stub.Run.decide` ← `Handler.do_POST`; `kind_of` ← `decide` (record mode, miss record) — the stub has no other
  importer than the harness tests (`test_chat_stub.py`) and `oracle_run.py`/`f_h_acceptance.py`/`lab_chat_setup.py`
  (which talk to it over HTTP with `fail` rules of kinds `batch`/`levels` only; grep). The new kind is additive.

### Refusal sweep (`artifact_enrichment` as a refusal name), classified before any edit

Grep `"artifact_enrichment"` / `artifact_enrichment\b` over `*.go *.py *.json *.md *.ts *.tsx` outside `vendor/`:

| Hit | Class | Action |
|---|---|---|
| `vision_sidecar/canonical_plan.py:414-416` | producer | remove; restructure so no empty block remains |
| `vision_sidecar/testdata/plan_enrichment_golden.json` (10 `refused` lists) | refusal-list golden | regenerate from `plan()` output (no generator exists; S1 wrote it) |
| `vision_sidecar/testdata/fork_settings_golden.json` (`DocumentService._maybe_queue_artifact_enrichment` call names) | unrelated (call name) | none — the file carries no plan `refused` list (`"refused"` occurs 3 times, all `reset_document_for_reparse` fixture flags) |
| `harness/gen_fork_settings_golden.py:598,638,842`, `test_fork_settings_golden.py:243` | unrelated (call name) | none |
| `internal/forksettings/golden_test.go:420` | unrelated (call name) | none |
| `internal/ingestion/forkrun/enrichment.go:28` `EnrichmentTaskType` | unrelated (task type) | none |
| `internal/visioncanonical/plan_test.go:95,126,232` | reader of the refusal | update |
| `test_canonical_plan.py:188-191,233,520,714,733,901-944` | reader | update |
| `test_canonical_admit.py:172` (corpus label) | reader (case label; the corpus compares plan with the worker) | rename the case |
| `test_prodbug_index_writers.py:51`, `test_canonical_enrich.py:854`, `canonical_enrich.py:691` (module name) | unrelated | none |
| `vision_sidecar/CANONICAL.md:270-271,292` | contract doc | update |
| `docs/develop/go_lab_rebase_prompt.md:886,1208-1211,1459` | rebase invariant doc | update |
| `web/.../run-refusals.ts` (`RunRefusalCode`, `refusesArtifactEnrichment`), `run-refusal-note.tsx` (message key), `common-item.tsx:1487-1490`, `enrichment-override-dialog.tsx:115-118`, `__tests__/run-refusals.test.ts:30-31`, `__tests__/document-dialogs.test.tsx:407-432` (E2), `locales/*` `forkRunRefusalArtifactEnrichment` | reader of the refusal (UI note "refused by the lab parse run") | remove (dead after the removal) |
| `docs/develop/audits/**` (dated audits, design, handovers) | history | none |
| `docs/develop/rfc_go_vision_seam.md:37` ("artifact enrichment/reminting" in the product gate) | unrelated | none |

## Shape table (input shapes × code paths, one pin per cell)

`Image2TextConfig(tenant, id)` → `TenantModelDAO.GetByID` → `byID(lane image2text)` → `chatConfig(model_type
image2text)`; caller `Runner.Enrich` → `ChatEndpoint` → `requireChatKey` (cloud).

| Cell | Shape | Path | Expected | Pin |
|---|---|---|---|---|
| R1 | TCM-shaped 32-hex id, `model_type` = image2text bit (8), active, own provider, instance `base_url` | by id | config: `ref` = id, factory/name of the rows, `model_type image2text`, `api_base` = base_url, `max_tokens` 8192, `runtime_model_name` = model name, `mode` empty | P37 `TestImage2TextConfigP37` + oracle |
| R2 | chat-only bit (1) | by id | refused (cannot be used as image2text) | P37 + oracle |
| R3 | vision_retrieval-only bit (128) | by id | refused | P37 + oracle |
| R4 | embedding-only bit (2) | by id | refused | oracle |
| R5 | chat + image2text bits (9) | by id | config | oracle |
| R6 | status `inactive` / `unsupported` | by id | refused / refused | P37 + oracle |
| R7 | provider of another tenant | by id | `ErrChatForeignProvider` (the fork admits joined tenants; Go does not, as for chat) | P37 + oracle |
| R8 | unknown id (no tenant_model row; the fork tries the legacy tenant_llm id) | lookup | refused (`ErrVLMLegacyModel`) | P37 + oracle |
| R9 | model extra `max_tokens`/`runtime_model_name`/`profile`/`is_tools`; instance profile/runtime name; stored-key `is_tools`; instance `is_tools` not consulted | by id | the fork's values | oracle |
| R10 | stored key in `api_key_payload` form | by id | `ErrChatKeyPayload` (Go stricter on purpose, as for chat) | P37 |
| R11 | empty id | entry | refused before any lookup | P37 |
| C1 | `ChatConfig` by id with an image2text-only model | chat by id | still refused (no image2text acceptance by id) | existing oracle case "by id, image2text-only (no fallback by id)" |
| C2 | `ChatConfig` provider path with an image2text-only model | provider instance | still a chat config (fallback kept) | existing `TestChatModelResolverFallsBackToImageToText` |
| W1 | `NewForkModels(...).Image2TextConfig` over seeded rows | service wiring | the resolver's config (no refusal) | `TestForkModelsResolveTheLaneModel` (service) |
| E1 | lane on, stub mode | `Enrich` | `mode stub`, `api_base` = stub URL (applied once) | existing `TestRunnerEnrichBuildsTheRequest/vision_on,_lane_on` |
| E2 | lane on, cloud mode, key present / key missing | `Enrich` | `mode cloud`, `api_base` = resolved base_url / error before the call | new subtest `lane on, cloud` |

Plan refusal (producer `admission`, readers plan/admit/Go):

| Cell | Shape | Expected | Pin |
|---|---|---|---|
| A1 | enrichment on (dataset), PDF, no other stage | `refused []`, verdict `enabled` | `test_refusal_predicates` (new admitted cell), golden |
| A2 | enrichment on beside vision | `refused []`, `vision true` | `test_other_stages_still_refuse_beside_vision` |
| A3 | enrichment on, EPUB | `refused []` | `test_epub_other_stages_still_refuse` |
| A4 | enrichment on + heading prefix | `["artifact_heading_prefix"]` | `test_heading_prefix_is_refused_by_name` |
| A5 | enrichment on + non-hex model | `["artifact_enrichment_vlm_model"]` | `test_vlm_model_shape_…`, Go `plan_test` |
| A6 | golden cases (16) | `refused` = plan output; label set {heading prefix, vlm model} | `test_enrichment_verdict_equals_the_forks_functions`, `TestPlanEnrichmentGolden` |
| A7 | Go `Runner.Run`/backfill with an enabled verdict and `Refused []` | runs / queues | existing S4 pins (`fork_enrichment_test.go:117,170`, `enrichment_test.go:543`) |

Chat stub `adjudication` rule (`Run.decide`):

| Cell | Shape | Expected | Pin |
|---|---|---|---|
| S1 | adjudication request (user text part = locator JSON), rule keyed on its `member_ids`, `decision merge` | 200, `{"decision":"merge","member_ids":<locator ids>}`, transcript `kind adjudication`, `member_ids`, hit | `test_chat_stub` new |
| S2 | two candidates, rules merge / split by `member_ids` | each answered by its own rule | `test_chat_stub` (kills "ignore member_ids") |
| S3 | same locator, different crops (data URIs) in the body | same answer (not keyed on the body hash) | `test_chat_stub` (kills "key on the whole body") |
| S4 | adjudication request without a matching rule, strict | miss, 500, recorded | `test_chat_stub` |
| S5 | `fail` rule `{"kind":"adjudication","member_ids":…,"action":"error_text"}` / `http500` | `**ERROR**` 200 / 500 for that candidate only | `test_chat_stub` |
| S6 | TOC batch/levels requests in the same run | unchanged fixture/hash behaviour | existing `test_chat_stub` tests |
| L1 | lab tier: 3 candidates, 2 settled in the store, stub strict | 1 call, `reused 2`, done | P43 `LabStubLaneTests` |
| L2 | lab tier: 5 candidates cap 3 via the stub | 3 calls, stopped at cap | P41 through the stub |
| L3 | lab tier: candidate 2 `error_text` via the stub | 2 calls, 1 error | P42 through the stub |

## Group A: lane model resolver (P37)

Change: `ChatModelResolver.Image2TextConfig` (`chatmodel.go`) looks the id up as a `tenant_model` row and runs the
shared `byID`, now parameterized by a `modelLane` (capability bit, config `model_type`, error noun); `chatLane` keeps
the chat bit (ChatConfig unchanged, its provider-instance fallback untouched), `image2TextLane` requires the vision
bit (`calculate_model_type("image2text")`). An unknown id is `ErrVLMLegacyModel` (the fork then tries the legacy
tenant_llm id). `forkModels.Image2TextConfig` delegates to it; `errNoImage2TextResolver` is deleted. `chatConfig`
takes the model type. `Enrich` is unchanged: it applies `ChatEndpoint` once and `requireChatKey` in cloud mode.

Oracle: `harness/gen_chat_resolution.py image2text` runs the vendored `get_model_config_by_id(tenant,
LLMType.IMAGE2TEXT, id)` over 21 row sets → `testdata/image2text_resolution_cases.json` (11 resolved, 10 raised). The
argument is read before the bootstrap (it replaces `sys.argv`; the first run silently printed the chat cases).
Lab image, worktree over `/sidecar`: both modes rc 0; the chat output is byte-identical to the committed
`chat_resolution_cases.json` (`cmp`).

Tests: `go-lab-test.sh ./internal/ingestion/forkrun/... ./internal/ingestion/service/...` → both ok;
`-run 'Image2Text|ForkModels|RunnerEnrichBuilds|ChatModelResolver' -v -count=1` → all PASS
(`TestImage2TextConfigMatchesTheFork`, `TestImage2TextConfigP37`, `TestForkModelsResolveTheLaneModel`,
`TestRunnerEnrichBuildsTheRequest/lane_on,_cloud` new).

| Mutant | Edit | Result |
|---|---|---|
| A1 (brief's) | `Image2TextConfig` reuses `ChatConfig` | KILLED: `TestImage2TextConfigMatchesTheFork`, `TestImage2TextConfigP37` |
| A2 | lane bit accepts chat too | KILLED: both lane tests (chat-only cell) |
| A3 | lane config `model_type chat` | KILLED: both lane tests |
| A4 | drop the `inactive` check | KILLED: chat oracle + both lane tests |
| A5 | drop the foreign-provider check | KILLED: chat oracle, chat refusals, both lane tests |
| A6 | `forkModels` keeps the old refusal | KILLED: `TestForkModelsResolveTheLaneModel` |
| A7 | `Enrich` skips `ChatEndpoint` for the lane | KILLED: `lane_on,_cloud`, `vision_on,_lane_on` |
| A8 | `Enrich` skips `requireChatKey` | KILLED: `lane_on,_cloud` |
| A9 | chat lane accepts the image2text bit by id | KILLED: chat oracle ("by id, image2text-only"), P37 |
| A10 | model-extra `max_tokens` ignored | KILLED: `TestImage2TextConfigMatchesTheFork` |

10/10 killed (driver `mutate.py` from the S4 session, overlay per mutant, narrowed `-run`).

## Group B: chat-stub `adjudication` rule (P43; P41/P42 through the stub)

Change (`harness/chat_stub.py`): an adjudication request is recognised by its user text (the string, or the text
parts of a multimodal content list) being exactly the locator JSON `{"member_ids", "reason"}`
(`artifact_enrichment.py:1077`); it is matched **before** the hash lookup (its body carries the crops as data URIs),
in both modes, by the run spec's new `adjudications` list (`{"decision"[, "member_ids"]}`; a keyed answer wins over
an unkeyed one; none is a miss, HTTP 500). The answer is the body S3's FakeChat sends:
`{"decision": d, "member_ids": <locator ids>}`. `fail` rules gain an optional `member_ids` key for the `adjudication`
kind (`http500`, `error_text` as before). The transcript line carries `member_ids`; the summary counts the kind. A
malformed `adjudications` spec is a 400 at begin. Existing kinds, strict/record modes and the fixture/transcript
directories are unchanged.

Wiring of the lab tier (verified, not assumed): `LabStubLaneTests` hosts `chat_stub.Handler` on loopback in the test
process (fixtures/transcripts redirected to a temp dir, restored after), passes its port as the run's chat port
(`b.allow_endpoint` admits it), and each spec carrying `stub` makes INNER begin `PUT /_run/<spec>` and end `DELETE`
around `enrich()`; the VLM `api_base` is `http://127.0.0.1:<stub>/v1` (the stub serves only `/v1/chat/completions`).
FakeChat is not started in this class. The pins assert the stub's own summary (`mode strict`, `requests`, `hits`,
`misses 0`, `kinds {"adjudication": n}`) and transcript member ids.

`fixture_chunks(pairs=3)` gives P43's literal shape (3 candidates). Cells: L1 `stub_reuse` (candidates 0, 1 seeded
merge/split; the stub has one keyed answer, for candidate 2) → `done`, vlm `{calls 1, reused 2, errors 0,
stopped_at_cap false, candidates 3}`, stub 1 request, 1 hit, 0 misses; L2 `stub_cap3` → 3 calls (candidates 0-2 in the
transcript), stopped at cap; L3 `stub_error2` (`error_text` keyed on candidate 1) → calls 2, errors 1, transcript
`[(c0, None), (c1, "error_text")]`.

Runs: host `python3 -B -m unittest test_canonical_enrich test_chat_stub` → Ran 76, OK (skipped=20); host
`test_chat_stub` alone → Ran 13, OK. Lab image (worktree over `/sidecar`): `test_canonical_enrich.LabStubLaneTests`
→ Ran 3, OK (51 s); `test_canonical_enrich test_chat_stub` → Ran 76, OK (148 s), MARKER `/sidecar/canonical_enrich.py`.

| Mutant | Tier | Edit | Result |
|---|---|---|---|
| SM1 (brief's "ignore member_ids") | host stub | answer = first answer regardless of member ids | KILLED: 3 adjudication tests |
| SM2 (brief's "key on the whole body") | host stub | no adjudication branch (hash lookup) | KILLED: 3 adjudication tests |
| SM3 | host stub | fail rule ignores `member_ids` | KILLED: `test_failure_rules_name_one_candidate_or_every_adjudication` |
| SM4 | host stub | transcript without `member_ids` | KILLED: 2 tests |
| SM5 | host stub | multimodal content not read | KILLED: 4 tests |
| SM6 | host stub | unkeyed answer wins over keyed | KILLED: `test_a_keyed_answer_wins_…` |
| SM7 | host stub | malformed `adjudications` accepted | KILLED: `test_a_malformed_adjudication_answer_is_refused_at_begin` (+ cascade) |
| LB1 (brief's "count reused as calls") | lab | `GatewayDecisionStore.get` hit also counts a call | KILLED: P43 |
| LB2 | lab | stub keyed on the whole body | KILLED: P41, P42, P43 via the stub |
| LB3 | lab | stub ignores member ids | SURVIVED (expected: the lab specs carry one keyed answer and only candidate 2 is asked; SM1 kills it at the stub tier) |

9/10 killed; the survivor is covered by SM1. Driver: session scratchpad `mut/pymut.py` (host: a scratch copy of the
test and `harness/` with the mutant; lab: `-v <mutant>:/sidecar/<path>:ro`).

## Group C: plan refusal `artifact_enrichment` removed (G1)

Change: `canonical_plan.admission` no longer appends `artifact_enrichment`; the `enrichment` predicate stays and gates
`artifact_enrichment_vlm_model` and `artifact_heading_prefix` (no empty block: the predicate is a plain assignment
with a comment naming the follow-up). Readers updated per the sweep table (Impact section):

- Golden `testdata/plan_enrichment_golden.json`: no generator exists (S1 wrote the file); scripted transform dropping
  the label from each case's `refused` (same `indent=2`, `ensure_ascii=False` round-trip as the original, header and
  source digests untouched). `git diff`: 10 cases changed, only `refused` lines (6 lists become `[]`, 4 lose their
  first entry). The lab-tier `test_enrichment_verdict_equals_the_forks_functions` asserts `plan()` emits exactly the
  golden's `refused` for every case — the proof the transform equals the producer.
- `test_canonical_plan.py`: the refusal tables lose the `artifact_enrichment` row and gain an admitted cell each
  (PDF `test_refusal_predicates`, EPUB `test_epub_other_stages_still_refuse`, vision
  `test_other_stages_still_refuse_beside_vision`: `refused []` with the verdict `enabled`); the heading-prefix and
  VLM-shape tests expect the named refusal alone; the serializer's "other refusal" cell now uses
  `artifact_heading_prefix` as the sibling (S1 mutant G14b stays killable); the golden label set is
  `{artifact_heading_prefix, artifact_enrichment_vlm_model}`.
- `test_canonical_admit.py` corpus: case renamed `artifact enrichment admitted` (the corpus compares plan with the
  worker, both through the same `admission`).
- Go `internal/visioncanonical/plan_test.go`: `refRefused` carries the VLM refusal alone; "other refusal" uses
  `artifact_heading_prefix`; the golden label list drops the entry. No Go production code names the refusal
  (`Runner.Run`, `admitResources` and the backfill gate on "any refusal"); the S4 enqueue pins already use plans with
  `Refused: []` and an enabled verdict (A7).
- Web (dead reader of the refusal): `RunRefusalCode` member, `refusesArtifactEnrichment`, the message key and the
  English string `forkRunRefusalArtifactEnrichment` (only `en.ts` has it), the note under the dataset toggle
  (`common-item.tsx`) and in the document override dialog (with its now-unused KB fetch and effective-state
  computation), the predicate's unit case; `document-dialogs.test.tsx` E2 becomes one cell: a dataset with
  enrichment on shows no run-refusal note.
- Docs: `CANONICAL.md` (the verdict paragraph and the refusal table row), `go_lab_rebase_prompt.md` (`:886` stage list
  with a dated note, `:1208-1211` vision invariant, `:1459` TOC invariant).

Runs: host `python3 -B -m unittest test_canonical_plan test_canonical_admit test_fork_settings_golden` → Ran 85, OK
(skipped=39); `vendor_tool.py verify` → `verified: true` (1297 files; `static_dependency_complete false` with the two
known missing local imports, unchanged); Go `./internal/visioncanonical/... ./internal/forksettings/...` → ok; web
(node_modules symlinked from `ragflow_go-d24a`, the same `package.json`, as `ragflow_go-d24b` does): `npx tsc
--noEmit` → 205 errors, none in a touched file (pre-existing elsewhere: `admin-service.ts`, `knowledge-service.ts`,
…); `npx jest --no-cache --coverage=false run-refusals.test.ts document-dialogs.test.tsx` → 2 suites, 24 tests passed.

| Mutant | Edit | Result |
|---|---|---|
| C1 (G14b on the new sibling) | `validEnrichment` accepts a non-hex model beside any refusal | KILLED: `TestValidatePlanResult` ("model ref, enrichment on, other refusal") |
| W1 | the three web files and `en.ts` at HEAD (the note back) | KILLED: `E2: the lab runs artifact enrichment, so the dialog shows no run refusal` |
| PC1 | lab: `admission` appends `artifact_enrichment` again | KILLED: `test_enrichment_verdict_equals_the_forks_functions` (10 golden cases), `test_refusal_predicates`, `test_epub_other_stages_still_refuse`, `test_other_stages_still_refuse_beside_vision`, `test_heading_prefix_is_refused_by_name`, `test_vlm_model_shape_…` |
| PC2 | the same, against `test_canonical_admit` | SURVIVED (expected: the corpus compares plan with the worker, both through the same `admission`; PC1 pins the removal) |

3/4 group C mutants killed plus the expected PC2 survivor. One golden case name still said "refused by name beside
artifact_enrichment"; renamed (no reader keys on it; host plan test, lab `test_canonical_plan` Ran 46 OK and Go
`visioncanonical` ok re-run after the rename).

Lab image, worktree over `/sidecar` (README "Lab-runtime test suite" mounts): `test_canonical_plan` Ran 46 OK,
`test_canonical_admit` Ran 13 OK, `test_fork_settings_golden` Ran 27 OK, `test_prodbug_index_writers` Ran 79 OK.
`pyright --project vision_sidecar/pyrightconfig.lab.json` → 6 errors, 9 warnings (the S3/S4 baseline; all unresolved
imports of the host); `pyright harness/chat_stub.py` → 3 errors, the same three Optional accesses as the file at
`1f8d3db00`.

## Full runs after all three groups

- Go, the S4 package list (`./internal/entity/... ./internal/visioncanonical/... ./internal/ingestion/...
  ./internal/forkquery/... ./internal/service/... ./internal/dao/... ./internal/forksettings/... ./internal/common/...
  ./internal/server/...`): 53 packages ok, 0 FAIL, rc 0 (run before the golden case rename, which only the
  `visioncanonical` package reads; re-run ok).
- Sidecar lab tier: `test_canonical_enrich test_chat_stub` Ran 76 OK; the four plan-side modules above.
- Extra lab modules: `test_vendor` Ran 22 OK, `test_canonical_index_chat` Ran 56 OK. Lab scope = these eight modules
  (enrich, chat_stub, plan, admit, fork_settings_golden, prodbug_index_writers, vendor, index_chat), not all 34.
- Web: `oxlint` on the seven touched files rc 0.

## Final report

Commits: `22cec8144` (A: lane resolver, P37), `c080459e5` (B: stub `adjudication` rule, P43 + P41/P42 via the stub),
`d5084c695` (C: refusal removal, goldens, web, docs), plus this report commit.
Tests: Go S4 list 53 ok / 0 FAIL; host sidecar plan/admit/settings 85 OK, enrich+stub 76 OK; lab image 8 modules OK
(46, 13, 27, 79, 76 incl. 3 new stub-lane, 22, 56); vendor verify true; pyright unchanged (6/9; stub 3 pre-existing);
web jest 24 passed, oxlint rc 0, tsc 205 errors none in a touched file (grep; no HEAD baseline count taken).
Mutants: 22/24 killed (A 10/10, B 9/10, C 3/4 incl. web W1); survivors LB3 (stub ignores member ids — killed at the
stub tier by SM1) and PC2 (admit corpus is plan≡worker — the removal is pinned by PC1), both expected.
Deviations / brief corrections:
- `fork_settings_golden.json` carries no plan `refused` list (its hits are `_maybe_queue_artifact_enrichment` call
  names): not regenerated. `plan_enrichment_golden.json` has no generator: scripted transform, `plan()` equality in
  the lab tier is the proof; one stale case name renamed.
- Added a fork oracle for the lane resolver (`gen_chat_resolution.py image2text` → `image2text_resolution_cases.json`;
  chat output byte-identical).
- The stub also takes an unkeyed `adjudications` answer (design said keyed on the locator): acceptance A2 runs on
  real documents whose member ids are not known up front; keyed answers win.
- `fixture_chunks(pairs=)` for P43's literal 3-candidate shape (S3's 5/2/3 FakeChat pin kept).
- The dead web run-refusal note was removed (design Q5 listed `web/` unchanged; the brief asked for dead readers).
Unverified: `Image2TextConfig` on MySQL (SQLite only); any real lane call (A2); `labModels.Image2TextConfig`
(manual replay, not compiled here) still refuses — it runs no enrichment.
Open risks: a DB error inside `Image2TextConfig` is wrapped as `ErrVLMUnresolved` → lane `unresolvable_model`, not
retried (S4 classification, now reachable; pre-existing class); `chatConfig`'s own errors on the lane path still say
"chat model" (cosmetic); the stub detects a lane request only by the exact locator keys `{member_ids, reason}` — a
fork prompt change becomes a loud strict-mode miss, not a silent answer.
Unrelated finding: `go_lab_rebase_prompt.md:1793` still says the backfill is "decided and logged by name (no lab
queue)", stale since S4.

## Review r1 fix (codex r1, `scratchpad/s5_review_r1.md`; F1 High, F2 Medium, F3 Low, all verified by the main agent)

### Impact checked (before any edit)

- `Runner.Enrich` (`enrich.go:91`) ← `Ingestor.runForkEnrichment` (`service/fork_enrichment.go:164`) and the
  enrich tests. Its result goes to `ClassifyEnrichment` (← `runForkEnrichment:167` + 4 tests). `ErrVLMUnresolved`
  is used only by `Enrich` (`:122`, `:125`), `ClassifyEnrichment` (`:408`) and two tests (`enrich_test.go:75,231`):
  with F1/F2 no path produces a model-shaped setup error any more, so the sentinel and its classify branch are
  deleted; a resolved config that disagrees with the reference (a Go invariant) is a plain setup error.
- `ChatModelResolver.byID` ← `ChatConfig`, `Image2TextConfig`; the DB-read wrapper keeps the error text, so
  `ChatConfig`'s errors are unchanged byte for byte.
- `visioncanonical.EnrichRequest` (one new field) ← `Runner.Enrich` (builder), `CallEnrich`/`validEnrichRequest`,
  `TestEnrichRequestCarriesTheSidecarsFields` (the REQUEST_FIELDS cross-check), the enrich tests. Sidecar:
  `REQUEST_FIELDS`, `read_enrich_request`, `check_inputs` (lane ⇔ slot), `vlm_lookup`, `EnrichRun.outcome`,
  `endpoints` (unchanged: no slot, no VLM endpoint), `test_canonical_enrich` (`enrich_request` builder).
- Web F3: `run-refusals.ts` (`RunRefusalCode`, predicates), `run-refusal-note.tsx` (key map), `HeadingPrefixToggle`
  (`common-item.tsx`), the document override dialog, `en.ts`.

### Shape table

| Cell | Shape | Path | Expected | Pin |
|---|---|---|---|---|
| U1 | lane model refused (model-shaped) + candidates | Go `Enrich` → sidecar `vlm_unresolvable` → fork bundle None | call made: slot null, cap 0, `vlm_unresolvable true`, no gateway VLM; groups written + GC, no stamp, `lane_failed` calls 0 → row lane `unresolvable_model` | Go `lane model refused`; lab `unresolvable` |
| U2 | lane model refused + 0 candidates | same | `done`, stamped | lab `unresolvable_none` |
| U3 | resolvable, cap 0, candidates | bounded adjudicator | `lane_failed` capped, 0 calls | lab `cap0` |
| U4 | `vlm_unresolvable` not a bool / with a slot / with cap > 0 / missing | `read_enrich_request` | `BoundaryError("vlm_unresolvable")` / same / same / fields | host `test_rejections_by_name` |
| U5 | `vlm_unresolvable` with the lane gate closed; slot null without the flag while the gate is open | `check_inputs` | `vlm_inputs` both | host `test_vlm_slot_must_match_the_lane_gate` |
| U6 | `vlm_lookup` unresolvable: the exact (tenant, IMAGE2TEXT, picker) / another tenant | adapter | `LookupError` (an `Exception`, caught by the fork's `except Exception`) / `SideEffectDenied` | host `test_vlm_lookup` |
| U7 | Go `validEnrichRequest`: flag with a slot / with a cap | Go | refused | `TestEnrichRequestValidation` |
| U8 | shared golden `testdata/go_enrich_request_lane_unresolvable.json` | Go round-trip + sidecar read/check | equal JSON / admitted | `TestEnrichRequestLaneUnresolvableGolden`, host `test_lane_unresolvable_golden` |
| T1 | `tenant_model` read fails (table dropped) | `Image2TextConfig` | error, not `ErrVLMModelRefused` | `TestImage2TextConfigStoreErrorsAreNotRefusals` |
| T2 | provider / instance read fails | `byID` | same | same |
| T3 | every P37 / oracle refusal | `Image2TextConfig` | `errors.Is(ErrVLMModelRefused)` | P37 + oracle |
| T4 | store error at `Enrich` | Go | no call; setup error → `ClassifyEnrichment` retryable `setup:` | Go `lane model store error` |
| W1 | enrichment on + heading prefix on (dataset form / document dialog effective state) | web | note `artifact_heading_prefix` | jest |
| W2 | heading prefix on, enrichment off | web | no note | jest |

### Changes

- F1, Go: `Runner.Enrich` sends the run when the lane's model is refused from its rows (`ErrVLMModelRefused`), with
  `VLMUnresolvable: true`, no slot, cap 0, no gateway `VLM` (the attempt then admits no decision write). A resolvable
  lane is unchanged. `ErrVLMUnresolved` and `ClassifyEnrichment`'s setup branch for it are deleted (no producer is
  left); the run's `lane_failed` with zero counts already classifies as lane `unresolvable_model` (not re-published,
  S4 rule), and `done` stays `done`. `visioncanonical.EnrichRequest` gains `vlm_unresolvable`; `validEnrichRequest`
  refuses it beside a slot or a cap.
- F1, sidecar (`canonical_enrich.py`): `vlm_unresolvable` joins `REQUEST_FIELDS`; `read_enrich_request` requires a
  bool and, when true, a null slot and cap 0 (`vlm_unresolvable` otherwise); `check_inputs` keeps the lane ⇔ (slot
  or flag) invariant strict (`vlm_inputs`); `vlm_lookup` raises `LookupError` (an `Exception`, which the fork's
  `except Exception` at `artifact_enrichment.py:1042` catches) for the exact (tenant, IMAGE2TEXT, picker) and still
  denies anything else with `SideEffectDenied`; `outcome()` counts the flag as "lane on". Shared golden
  `testdata/go_enrich_request_lane_unresolvable.json` (written from the test builder, read by both sides). Contract:
  `CANONICAL.md` (request fields); design §3.2 row "lane unresolvable model" amended (the deviation note).
- F2: `Image2TextConfig` wraps every refusal that follows from the rows in `ErrVLMModelRefused` (no row, inactive,
  unsupported, missing bit, foreign provider, key payload, bad extras, a missing provider/instance row, empty id); a
  failed store read (`GetByID` error that is not "not found", via a text-preserving `storeReadError` in `byID`) is not
  wrapped, so `Enrich` returns a setup error and the row is retryable (`setup: …`), as `admitModels`. `ChatConfig`'s
  error texts are unchanged (the wrapper delegates `Error()`).
- F3, web: `RunRefusalCode` `artifact_heading_prefix`, `refusesArtifactHeadingPrefix(enrichment, headingPrefix)`,
  key `forkRunRefusalArtifactHeadingPrefix` (`en.ts`; the only locale with the other refusal keys), the note under
  `HeadingPrefixToggle` (watching the form's enrichment flag) and in the document override dialog (effective state:
  the document's override, else the dataset's flag — the dataset fetch is back for this). oxfmt/oxlint on the 8 files.

### Runs

- Go narrow `./internal/visioncanonical/... ./internal/ingestion/forkrun/... ./internal/ingestion/service/...`
  `-count=1` → ok.
- Lab image `test_canonical_enrich test_chat_stub` → Ran 80, OK (the 3 new lab cells: `unresolvable` lane_failed
  with calls 0 / candidates 5, groups 1, ordinary_written 1, gc_removed 1, no version, no decision route, progress
  names `unresolvable_model`; `unresolvable_none` (`fixture_chunks(pairs=0)`) done and stamped; `cap0` lane_failed,
  stopped_at_cap, 0 calls).
- Host `test_canonical_enrich test_chat_stub test_canonical_plan test_canonical_admit` → Ran 139, OK (skipped=61);
  `vendor_tool.py verify` → true; pyright lab project 6 errors / 9 warnings (baseline).
- Web: jest per suite (`--runInBand`; the five suites in one worker pool crashed a jest child once, each suite alone
  passes): run-refusals 7, heading-prefix-refusal 2 (new), document-dialogs 20, save-body 3,
  artifact-enrichment-toggle 17, all passed. `tsc --noEmit`: 205 errors at `1f8d3db00` (pre-S5), 205 at `84d667f06`,
  205 now, the same set (diff of the sorted messages without positions empty).

### Mutants (r1)

| Mutant | Edit | Result |
|---|---|---|
| R1 | `Enrich` returns the refusal (the S4 abort) | KILLED: `lane_model_refused` |
| R2 | every resolver error taken as unresolvable | KILLED: `lane_model_store_error` |
| R3 | store read errors wrapped as refusals | KILLED: `TestImage2TextConfigStoreErrorsAreNotRefusals` |
| R4 | a missing provider/instance row taken as a store error | KILLED: `TestImage2TextConfigP37` |
| R5 | request flag never set | KILLED: `lane_model_refused` (first attempt did not compile; rewritten) |
| R6 | `validEnrichRequest` admits the flag beside a slot | KILLED: `TestEnrichRequestValidation` |
| R7 | unknown id not wrapped as a refusal | KILLED: lane oracle + P37 |
| PU1L | lookup denies (`SideEffectDenied`) instead of raising | KILLED: `test_vlm_lookup` |
| PU2L | `check_inputs` ignores the flag | KILLED: `test_lane_unresolvable_golden`, `test_vlm_slot_must_match_the_lane_gate` |
| PU3L | the flag admitted beside a slot / cap | KILLED: `test_rejections_by_name` |
| PU4 | `outcome()` ignores the flag | KILLED (lab): `test_a_lane_model_refused_in_go_still_writes_the_deterministic_groups` |
| PU5 | lookup denies, lab | KILLED (lab): same |
| W2 | heading-prefix predicate ignores enrichment | KILLED: run-refusals, heading-prefix-refusal, document-dialogs |
| W3 | dialog ignores the document override | KILLED: `E2: a document enrichment opt-out lifts the heading-prefix refusal` |

14/14 killed. (PU1–PU3 first ran under the host driver, which copies only the test and `harness/`: they "failed" on
an import error, so they did not count; re-run as PU1L–PU3L in the lab image on the host classes with the overlay.)

Full runs after the fix: Go S4 package list 53 ok / 0 FAIL, rc 0; lab image `test_canonical_plan` Ran 46 OK,
`test_canonical_admit` Ran 13 OK (plus enrich + chat_stub Ran 80 OK above).

Remaining risk (r1): the Go-side refusal set is the fork's raise set as the oracle pins it (21 row sets), plus the
lab's own stricter refusals (joined tenants, `api_key_payload`), which now also take the fork's "unresolvable model"
path rather than aborting; a resolved config disagreeing with its reference is a plain retryable setup error (a Go
invariant, unreachable with the shared resolver). Not verified: any real run (A1/A2), the new SQL paths on MySQL.

## Review r2 (codex gpt-6-astra, cap reached)

One finding, Low, display only, a regression of the F3 fix: `enrichment-override-dialog.tsx` `effective()` let a
document On beat an explicit dataset value. Fork precedence for both flags (`vision_rag.py:169-176`, `:251-256`): a
document False wins, else a set dataset value decides, else the document value. Fixed by the main agent; jest cell
"E2: a document ON does not override an explicit dataset enrichment OFF". Mutant (dataset value consulted only on
INHERIT) → that cell red, 1 failed / 20 passed; restored → 21/21. Web: 3 suites 30 passed (`--runInBand`), oxlint and
oxfmt clean on both files. F1/F2 verified clean by r2.

Remaining risk (operator decides at merge):
- PRE-EXISTING: any `lane_failed` with errors 0 and not capped is labelled `unresolvable_model` (label only; neither
  cause is re-published).
- PRE-EXISTING: the lane gate is enforced only by the sidecar's `check_inputs`.
- PRE-EXISTING lab deviations (joined tenants, `api_key_payload`, legacy tenant_llm ids) now take the fork's
  unresolvable path instead of aborting.
- UNVERIFIED: MySQL (SQLite only), a real lane call (A1/A2); reviewers did not re-run Go/lab/jest (the implementer did).
