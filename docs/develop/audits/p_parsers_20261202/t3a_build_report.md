# P-PARSERS T3a build report (implementer, 2026-12-04)

Design: `T3A_DESIGN.md` (sections 2.1-2.4 and the 3.1 override). Worktree `/home/jo/rf/ragflow_go-t3a`, branch
`t3a/image-egress`, base `bdc179666`. Not built here: 2.5 (deploy probes), 3.2 (window procedure).

## Impact checked

- `codegraph callers` (worktree index):
  - `admitModels` (`runner.go:757`): `Runner.run` `:377`, `Admissions.admitResources` `admit.go:332`,
    `PrepareEnrich` `enrich.go:134`, `VisualGraphInput` `visualgraph.go:115`, `TestExtrasAndTOCResolveTheEffectiveID`
    `extras_test.go:259`. Matches design table 1.
  - `ChatEndpoint` (`chatmodel.go:541`): `admitModels` `:782,:800,:823`, `PrepareEnrich` `enrich.go:156`,
    `abstain.resolveModel` `forkeval/abstain/command.go:405`, tests `figure_test.go:460,465`, `toc_test.go:438-461`.
  - `RequireImageKey`: `Runner.run` `:385` only. `RequireChatKey`: `requireChatKey` `runner.go:845`,
    `abstain.NewCommands` `wire.go:144`.
  - `newForkRunner`: `forkRunner` `fork_document.go:51`, `TestForkRunnerRefusesMoreLookaheadSlotsThanTheLockHas`.
  - `forkAdmissions`: `startForkAdmission` `fork_admission.go:58`, `TestForkAdmissionWiring`.
  - `codegraph impact Admissions`: 123 symbols, the outer reach is `internal/service/document/document_reparse_test.go`
    (fixture `newReparseFixture`) besides forkrun itself.
- Serena: not reachable from this agent (no MCP Serena tool in the toolset; the `serena` CLI has no per-tool
  invocation). Substitute for method values and composite literals: literal grep for `admitModels[^(]`,
  `ChatEndpoint[^(]`, `RequireImageKey[^(]` (no method-value use) and for `Runner{` / `Admissions{` / `ChatMode`
  field writes over `internal/` and `cmd/`.
- Construction sites (grep, compared with the lead's sweep): every site the lead named is present. Additional sites
  the sweep did not name, each with its reach:
  - `forkrun/runner_test.go:401` `testRunner` (no ChatMode): base of `figureRunner`/`tocRunner`; the figures tests go
    through `figureRunner`, which gets `ImageMode`.
  - `forkrun/toc_test.go:84` `tocRunner`, `:292`, `:316`, `:335`; `forkrun/extras_test.go:196`;
    `forkrun/enrich_test.go:258,:333,:344`: chat slot only (TOC, extras, enrichment lane); no figures verdict.
  - `forkrun/record_manual_test.go:216` (`//go:build manual`), `forkrun/visualgraph_test.go:998,1019,1023`,
    `ingestion/service/fork_document_test.go:150,357,399,428`, `fork_purge_open_test.go:167`,
    `fork_enrichment_test.go:60`: no ChatMode, no figures path.
  - `server/api/fork_admission_test.go:82` (`TestForkAdmissionWiring`) asserts the Admissions wiring: extended.
  - `forkeval/abstain/command.go:405` reaches `ChatEndpoint` (default-branch text change): `./internal/forkeval/abstain/...`
    added to the gate.
- Figures reach of the outer fixtures: the fake admitters' verdicts never set `FigureDescription`
  (`document_reparse_test.go:164`, `chunk_reparse_test.go:39`, `ingestion/service/fork_admission_test.go:206`), and their
  `ImageDefaultConfig` returns an error. None reaches the figures branch.

## Input-shape table (pins; one per cell)

| Pin | Cell (input shape) | Code path | Test |
|---|---|---|---|
| P1 | conf: no `fork_sidecar` section; section without `image_model` (with `chat_model: cloud`); explicit `stub` | `parseForkSidecarConfig` | `config.TestForkSidecarImageModelDefaultsToStub` (first loop) |
| P2a | conf `image_model`: `cloud`, `bogus`, `""` | config load (kept as written, chat stays stub) | same test (second loop) |
| P2b | `image_model`: `bogus`, `""` refused by name; `cloud` passes | `newForkRunner` | `service.TestForkRunnerRefusesAnUnknownImageModel` |
| P2c | same three values, `admit.workers: 1` | `startForkAdmission` | `api.TestForkAdmissionRefusesAnUnknownImageModel` |
| P2d | chat `cloud`, image `stub` (distinct) | `forkAdmissions` wiring | `api.TestForkAdmissionWiring` |
| P3-P6 | chat {stub, cloud} x image {stub, cloud}; figures + TOC + extras document | `Runner.run` -> `admitModels` | `forkrun.TestImageModeDecidesOnlyTheImageSlot` (image slot, index-request TOC slot, canonical-request extras slot: mode and base) |
| P7-P10 | same four cells; image probe (figures verdict) and chat probe (TOC + extras verdict), each with a fixture admitted only under its slot's own mode, plus a control with that slot's mode flipped | `admitResources` via `AdmitDocuments` | `forkrun.TestImageModeDecidesOnlyTheImageVerdict` |
| P11 | image cloud, chat stub; image key missing / blank; chat key present / missing | `run` key check | `forkrun.TestFigureCloudModeNeedsTheImageKeyBeforeThePurge` (A6, rewritten) |
| P12 | image stub, chat cloud, image key missing; figures + TOC; chat key present (runs, image slot stub) / missing (chat key refusal before purge) | `run` | `forkrun.TestImageStubNeverNeedsTheImageKey` |
| P12b | image cloud, image default unresolvable, image key missing | `run` | `forkrun.TestImageCloudUnresolvableNeedsNoKey` |
| P13 | image cloud, chat stub, enrichment lane model set, image key absent | `PrepareEnrich` | `forkrun.TestRunnerEnrichBuildsTheRequest/lane_on,_image_model_cloud` |
| P14 | `ChatEndpoint` mode `Cloud` | default branch | `forkrun.TestChatEndpointUnknownModeIsSlotNeutral` |
| S-T3a | parse request: cloud image slot + stub extras chat slot | sidecar `read_request`, `image_model_lookup`, `chat_model_lookup` (`_secret` patched to fail on the chat path) | `test_canonical.py::ImageSlotTests::test_cloud_image_slot_with_a_stub_chat_slot` |

Existing tests moved from `ChatMode = cloud` to `ImageMode = cloud` (design 2.4): A7 `TestFigureSameProviderTwoSlots`
(both modes cloud), A8 `TestFigureOtherProviderNeedsOnlyTheImageKey`, F1 `TestEndpointRefusedBeforeThePurge` (the
lane's own mode only, run and admission). A6 became P11.

P7-P10 construction note: one document carrying both slots cannot discriminate in the mixed cells (both slots share
`chat_stub_url`: the wrong stub mode on a cloud image slot is admitted whenever the stub chat slot's URL is valid).
Each cell therefore probes the image slot (figures verdict) and the chat slots (TOC + extras verdict) separately,
each under the cell's modes; the control flips only the probed slot's mode and must refuse. No design change: the
cells and the observed verdict are the design's.

## Units done

| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| 2.1 config key | PASS | `ImageModel` (`image_model`, default stub, same constants); both constructors refuse other values by name | `fork_sidecar_config.go`, `fork_document.go:65-67`, `fork_admission.go:41-43`; P1, P2a-c | config, constructors |
| 2.2 Go wiring | PASS | `endpointModes{chat, image, stubURL}`; figures branch uses `image`, TOC/extras `chat`; `Runner.ImageMode`, `Admissions.ImageMode`; key texts name `image_model`; `ChatEndpoint` default slot-neutral; comments `runner.go` ChatMode/ImageKeyFile/runOnlyChecks | P3-P14 | forkrun, constructors |
| 2.3 compose | PASS | ingestor image key mount (`create_host_path: false`); api chat key mount removed with comment; egress comment gains the image variant | compose extracts below | `docker/compose.go-app.yml`, `docker/compose.go-egress.yml` |
| 2.4 pins | PASS | table above; every Go mutant but M7 killed; sidecar mutants killed | mutation table | tests |
| 3.1 override + header | PASS | list form merges (each network once), api/admin byte-identical | compose extracts | `docker/compose.go-app.image-cloud.yml`, header `compose.go-app.yml:5-7` |
| template | PASS | `image_model: stub` under `chat_model: stub` with comment; `:75-83` comment corrected | `docker/config_go/service_conf.go-lab.yaml.tmpl` | template only; live conf untouched |

## Gate results

Go, lab script (`GO_LAB_BUILD=build-u2adm`, flock `.unit.lock`), packages `./internal/ingestion/forkrun/...
./internal/ingestion/service/... ./internal/server/... ./internal/service/document/... ./internal/service/chunk/...
./internal/forkeval/abstain/...` on the final tree:

```
ok  	ragflow/internal/ingestion/forkrun	25.990s
ok  	ragflow/internal/ingestion/service	9.540s
ok  	ragflow/internal/server	0.010s
ok  	ragflow/internal/server/api	0.121s
ok  	ragflow/internal/server/bootstrap	0.048s
ok  	ragflow/internal/server/config	0.022s
ok  	ragflow/internal/server/deepdoc	0.030s
ok  	ragflow/internal/service/document	23.832s
ok  	ragflow/internal/service/chunk	1.044s
ok  	ragflow/internal/forkeval/abstain	0.308s
```

First empirical run (production change plus only the two design-named fixtures, `figureRunner` and `admissionsFor`):
FAIL forkrun only, with exactly `TestFigureCloudModeNeedsTheImageKeyBeforeThePurge`, `TestFigureSameProviderTwoSlots`,
`TestFigureOtherProviderNeedsOnlyTheImageKey`, `TestEndpointRefusedBeforeThePurge` (the design's moved set) and
`TestEnrichmentRulesDigest` (see deviations); every other package ok. No other fixture reaches the figures branch.

Tagged compile (`BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration,manual,e2e"`, `-run XXX_none`): every target package
`ok [no tests to run]`; `internal/deepdoc/native` FAIL is the known model-file noise (not a target package).

Sidecar: `/home/jo/.venv/bin/python -B -m pytest -q -o cache_dir=<scratch>/pytest-cache vision_sidecar/test_canonical.py`
-> `73 passed, 8 skipped`; the new case passes alone (`-k cloud_image_slot_with_a_stub_chat_slot`: 1 passed). No
`manifest.json` change (the test file is not in the manifest; no vendored file touched).

## Mutation table (final pin set; each Go mutant overlaid read-only via BUILDER_EXTRA; unmutated control all PASS)

| Mutant | Change | Expected | Observed failing |
|---|---|---|---|
| M1 | struct default without `ImageModel: stub` | P1 | `TestForkSidecarImageModelDefaultsToStub` |
| M3 | `image_model` value ignored | P1/P2a | config test, `TestForkRunnerRefusesAnUnknownImageModel`, `TestForkAdmissionRefusesAnUnknownImageModel` |
| M4 | `newForkRunner` image check removed | P2b | `TestForkRunnerRefusesAnUnknownImageModel` |
| M5 | `startForkAdmission` image check removed | P2c | `TestForkAdmissionRefusesAnUnknownImageModel` |
| M6 | `forkAdmissions` `ImageMode: sidecar.ChatModel` | P2d | `TestForkAdmissionWiring` |
| M7 | `newForkRunner` `ImageMode: sidecar.ChatModel` | none (open risk) | none (survives) |
| M8 | figures branch uses `modes.chat` | P3-P11 | A6/P11, A8, F1, P3-P6 (mixed cells), P7-P10 (all four cells), P12 |
| M9 | TOC branch uses `modes.image` | P3-P10 | F1 chat lane, P3-P6, P7-P10 |
| M10 | extras branch uses `modes.image` | P3-P10 | P3-P6 and P7-P10, mixed cells |
| M11 | `Runner.endpointModes` image = ChatMode | run cells | A6/P11, A8, F1 image lane, P3-P6, P12 |
| M12 | `admitResources` image = ChatMode | P7-P10 | F1 image lane (admission half), P7-P10 all four cells (the flip control catches the same-mode cells) |
| M13 / M13b | image key texts back to `chat_model` (unreadable / empty) | P11 | `TestFigureCloudModeNeedsTheImageKeyBeforeThePurge` |
| M14 | key check keyed on `r.ChatMode` | P11, P12 | A6/P11, `TestImageStubNeverNeedsTheImageKey` |
| M15 | key check `r.ImageMode == cloud` without the resolved slot | P12b | `TestImageCloudUnresolvableNeedsNoKey` |
| M16 | `ChatEndpoint` default text back to `chat_model` | P14 | `TestChatEndpointUnknownModeIsSlotNeutral` |
| M17 | enrichment lane `ChatEndpoint(..., r.ImageMode, ...)` | P13 | `TestRunnerEnrichBuildsTheRequest` |
| M19 | `runOnlyChecks` chat key keyed on `r.ImageMode` | P12 (chat key required) | `TestImageStubNeverNeedsTheImageKey` |
| M20 | run key check calls `RequireChatKey(r.ChatKeyFile)` | P11 (chat key does not stand in) | A6/P11, A7, A8 |
| S1 | sidecar `image_model_key` reads `CHAT_KEY_FILE` | S-T3a | new case + `test_each_key_from_its_own_file` |
| S2 | sidecar `chat_model_key` opens the chat file in stub mode | S-T3a | new case |
| S0 | sidecar control (unmutated copy) | none | 20 passed |

Sidecar mutants ran from a scratch copy of `canonical_index.py` preloaded into `sys.modules` before pytest imported the
named test file (worktree file untouched); S1/S2 failing confirms the copy was the one imported. Not killed by design:
the redundant post-`Sub` `ImageModel = stub` reset was removed instead of kept as an equivalent mutant; PrepareEnrich's
and VisualGraphInput's `admitModels` calls resolve no chat-shaped slot, so their modes are unobservable there.

## Compose extracts

`docker compose -f docker/compose.go-app.yml [-f docker/compose.go-app.image-cloud.yml] config --no-env-resolution
--format json | jq ...` (no env var needed; output piped to `jq` only). With `--no-env-resolution` the resolved admin service has no
`environment` key and keeps `env_file` as a path (keys-only `jq` check), so the secret env file is not inlined.

- Base: api `/run/secrets/*` = `rerank-model-api-key`, `answer-db-password` (no `chat-model-api-key`); api networks
  answer-chat, answer-dashscope, answer-hf, answer-litellm, answer-rerank, answer-xai, chat-stub, lab (alias
  ragflow-api), model-egress; ingestor secret volumes = `[{source: /home/jo/rf/config_go/secrets/image-model-api-key,
  target: /run/secrets/image-model-api-key, read_only: true, create_host_path: false}]`, 16 volumes; ingestor
  networks chat-stub, lab, model-egress; ingestor extra_hosts null; no `cloud-chat` network.
- Base + override: ingestor networks exactly `chat-stub, cloud-chat, lab, model-egress` (each once);
  ingestor extra_hosts `["openrouter.ai=172.31.250.2"]`; ingestor volumes unchanged (16, same image key mount);
  `cloud-chat` = `{name: ragflow-go-lab_cloud-chat, external: true}`; `jq -c '.services.api, .services.admin' |
  sha256sum` identical with and without the override (`f448957b…`).

## Deviations from the design

1. `TestEnrichmentRulesDigest` (pin 37) digests `enrich.go` and `chatmodel.go`, both changed by design 2.2. The digest
   is re-recorded (`82d85211…`) at version 4, not raised: `enrich.go` passes the same chat mode through
   `endpointModes`, and the `ChatEndpoint` default branch is a text change on an unreachable branch, so no Go code
   outcome changes. The design did not name this pin.
2. P7-P10 probe each slot separately per cell (construction note above); the cells and the verdict observation are
   the design's.
3. Lab conf `image_model: stub`: not written (the brief forbids touching `/home/jo/rf/config_go`); only the template.
   The binary defaults to stub without the key, so the deploy is safe without it; the lead adds it at deploy.
4. Template comment: the brief says after T3a "only the ingestor mounts" the chat key. The standing compose mounts
   it nowhere after T3a (the ingestor list never had it; only cloud overrides such as the P4 harness add it). The
   comment says that.
5. Gate gained `./internal/forkeval/abstain/...` (reaches `ChatEndpoint`).

## Open items

- M7 survives: `newForkRunner`'s `ImageMode: sidecar.ImageModel` wiring has no unit pin (the constructor needs the
  cgroup admission, manifest, catalog, storage and engine). The same gap exists for `ChatMode` before T3a. Under
  `image_model: stub` a swap is invisible (both modes stub); the first cloud-window document would show it
  (image slot stub). Suggest a probe in the window procedure: the first figure document's request mode, or a
  log line.
- Serena was not reachable from this agent; references were checked with CodeGraph plus literal grep.
- Not done here (lead's): design 2.5 deploy probes, 3.2 window procedure, `cp -p` of the image key file, lab conf line,
  astra review of the compose diff and override.

## Guard reach (the two new start-up refusals)

- `newForkRunner` (`fork_document.go:65-67`): reached by `Ingestor.forkRunner` (`fork_document.go:51`), so an
  unknown `image_model` fails every fork-profile run and enrichment run of the ingestor (the runner is built once
  and its error returned to every caller), as `chat_model` already does.
- `startForkAdmission` (`fork_admission.go:41-43`): reached from `server.go:235` at API start only when
  `fork_sidecar.admit` is enabled; an unknown value fails API start-up (as `chat_model` does).
- Neither can fire on the live lab conf: the key is absent there, and an absent key loads as `stub` (P1).
  `abstain.NewCommands` has no image slot and does not check `image_model` (design table 1).

## Mode-reader sweep (Go, non-test)

`ChatModeCloud|ChatModeStub|.Mode` in `forkrun`, `forkindex`, `visioncanonical`: every reader is per slot. The run's
image key check reads `models.image.Mode`; `runOnlyChecks` (`runner.go:657`) and the enrichment lane
(`enrich.go:162`) read `r.ChatMode`; the gateway's cache namespaces read the TOC attempt's `Chat.Mode`
(`gateway.go:324`, set from `r.ChatMode` at `runner.go:987`) and the lane's `VLM.Mode` (`enrichment.go:149`, set from
`r.ChatMode`); `visioncanonical` validators check each slot's own mode. Nothing compares or shares the two modes.
`vision_sidecar/CANONICAL.md` already describes each slot's mode and key separately; no stale claim found there or in
`docker/README*`. `git status --ignored vision_sidecar`: clean (no `__pycache__`).

## Files changed

`internal/server/config/fork_sidecar_config.go`, `internal/server/config/fork_sidecar_config_test.go`,
`internal/ingestion/service/fork_document.go`, `internal/ingestion/service/fork_image_model_config_test.go` (new),
`internal/ingestion/service/fork_enrichment_test.go`, `internal/ingestion/service/fork_redelivery_test.go`,
`internal/server/api/fork_admission.go`, `internal/server/api/fork_admission_test.go`,
`internal/ingestion/forkrun/{runner.go, admit.go, enrich.go, visualgraph.go, chatmodel.go}`,
`internal/ingestion/forkrun/{image_mode_test.go (new), figure_test.go, admit_test.go, enrich_test.go,
enrichment_recovery_test.go, extras_test.go, vision_replay_manual_test.go}`,
`internal/service/document/document_reparse_test.go`, `vision_sidecar/test_canonical.py`,
`docker/compose.go-app.yml`, `docker/compose.go-app.image-cloud.yml` (new), `docker/compose.go-egress.yml`,
`docker/config_go/service_conf.go-lab.yaml.tmpl`, this report.

## Review round 1 fixes (sol r1 APPROVE WITH CHANGES; compose astra r1 APPROVE)

Reviews: `review_t3a_build_sol_r1.md`, `review_t3a_compose_astra_r1.md`. Tests only; no production change.

| Finding | Change | Mutant | Result |
|---|---|---|---|
| F1: A8 lost the only pin on the `(plan.TOC \|\| plan.LLMExtras)` half of `runner.go:657` | A8 `TestFigureOtherProviderNeedsOnlyTheImageKey` table-driven over chat {stub, cloud}: image cloud, chat key file missing, figure-only plan; both must run with the same slot assertions | M21: drop `(plan.TOC \|\| plan.LLMExtras) &&` | killed: `TestFigureOtherProviderNeedsOnlyTheImageKey/chat_cloud` fails, `/chat_stub` passes |
| F2: the `cloud` cases asserted only "not the refusal text" | runner case asserts the next check (`fork profile: fork_sidecar.child_sample_interval is required`); admission case the next check (`fork admission: read sidecar manifest: `) | M22 / M23: each constructor refuses `cloud` with another text | killed: `TestForkRunnerRefusesAnUnknownImageModel` (`image_model "cloud": err = fork profile: image_model cloud refused; want the next check`), `TestForkAdmissionRefusesAnUnknownImageModel` (same shape) |
| F3 | skipped beyond F1: F1's chat-cloud case with the chat key file missing covers it | - | - |

Gate (lab script, flock; `./internal/ingestion/forkrun/... ./internal/ingestion/service/... ./internal/server/...`):

```
ok  	ragflow/internal/ingestion/forkrun	25.736s
ok  	ragflow/internal/ingestion/service	9.961s
ok  	ragflow/internal/server	0.007s
ok  	ragflow/internal/server/api	0.119s
ok  	ragflow/internal/server/bootstrap	0.035s
ok  	ragflow/internal/server/config	0.019s
ok  	ragflow/internal/server/deepdoc	0.026s
```
