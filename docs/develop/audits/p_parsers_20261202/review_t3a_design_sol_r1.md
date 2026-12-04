# Review: T3A_DESIGN.md (sol r1)

Reviewer: codex gpt-6.2-sol (profile: default)

Codex 0.174.0 app binary, read-only sandbox, exit 0, tree left clean.
Each finding below was re-checked against the code by the invoking reviewer; severities adjusted where noted.
Scope: `docs/develop/audits/p_parsers_20261202/T3A_DESIGN.md` at c0761dbc8 (HEAD is now 2cffd279f, which only
touches `p_parsers_20261202/ENUMERATION.md`).

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `admitModels` (runner.go:757) | `codegraph callers` | `Runner.run` (runner.go:377), `Admissions.admitResources` (admit.go:332), `PrepareEnrich` (enrich.go:134), `VisualGraphInput` (visualgraph.go:115), `TestExtrasAndTOCResolveTheEffectiveID`. Only `run` and `admitResources` can set `figures`. |
| `ChatEndpoint` (chatmodel.go:541) | `codegraph callers` | `admitModels` (runner.go:782 TOC, :800 extras, :823 figures), `PrepareEnrich` (enrich.go:156), `abstain.resolveModel` (command.go:405), `TestModelEndpointRule` (figure_test.go:460,465), `TestChatEndpointAppliesTheChatMode` (toc_test.go:438-461). Vision branch uses `VisionConfig` directly. |
| `RequireImageKey` (runner.go:851) | `codegraph callers` | `Runner.run` only (runner.go:385), after `admitModels`, before the purge. |
| `newForkRunner` (fork_document.go:56) | `codegraph callers` | `Ingestor.forkRunner` (fork_document.go:51), `TestForkRunnerRefusesMoreLookaheadSlotsThanTheLockHas` (internal/ingestion/service). |
| `forkAdmissions` (fork_admission.go:91) | `codegraph callers` | `startForkAdmission` (fork_admission.go:58; chat_model validation at :38, only when `Admit.Enabled()`), `TestForkAdmissionWiring`. |
| `ForkSidecarConfig` (fork_sidecar_config.go:19) | `codegraph callers` + `GetForkSidecarConfig` readers | `parseForkSidecarConfig` (:368), ingestor runner, API admission/validate/query/probe/answer/eval wiring, abstain `NewCommands`, test fixtures. Figure-mode consumers: ingestor runner and API admission only. |

Key-file readers (grep for literals, reach by call path):
- Go: `ChatKeyPath` read only via `RequireChatKey` from `runOnlyChecks` (runner.go:653, ingestor run), `PrepareEnrich` (enrich.go:162, ingestor), abstain `ChatKey` (wire.go:144; `--fork-abstain` runs in the ingestor container per `p5_u2_exclusive_large_design.md:47`). No API-mode Go reader.
- Sidecar: `chat_model_key` callers are `canonical_index.py:147,673` (parse/index), `canonical_enrich.py:250,613` (enrich) and `canonical_abstain.py:86,251` (abstain). Query/probe read only the rerank key (`QUERY_READS`), answer only the DB password (`ANSWER_READS`); admit and validate read no key. So the claim "no API-side process reads /run/secrets/chat-model-api-key" holds; §2.3's "parse/index modes" list is incomplete (enrich, abstain) but every one of them is ingestor-side.
- Trace: `canonical_index.py:147` is `_read_chat_config` ← index request reader (:262, `fork-index.v1`); `:673` is `chat_model_lookup` ← `canonical_bootstrap.py:531` (parse) and `canonical_index.py:861` (index). `canonical.py:main` dispatches index/plan/enrich/vg/abstain/parse only; query, probe and validate have their own `read_request` (canonical_query.py:233, canonical_probe.py:59, canonical_validate.py:102) and call no key reader.
- Image slot resolution: `Models.ImageDefaultConfig` has one caller, `admitModels` (runner.go:814); `tenantImageDefault` has two, `run` (runner.go:378) and `admitResources` (admit.go:332). Slot-mode validators (`visioncanonical/index.go:251`, `abstain.go:265`) check each slot's own mode; no Go code compares the chat and image modes.
- Note: `canonical_bootstrap.py:207-209` admits `/run/secrets/chat-model-api-key` in every mode's audit hook (not per mode). Not a T3a defect; it is why the API-side claim rests on call paths, not on the hook.

## Findings

### F1. §3.2 / §4 D3: the mode switch has an admission gap between the two recreates
- UNIT: §3.2 steps 2 and 5
- SEVERITY: Medium (codex: High; downgraded, lab-only and operator-driven submissions)
- VERDICT: CHANGE
- REASON: Preflight checks the queue once; between the API recreate and the ingestor recreate, a re-parse can be admitted by one mode, purged (document_parse.go:160) and enqueued, then run by the other: an API in cloud with an ingestor still in stub writes stub descriptions in a paid window; an API in stub with an ingestor in cloud skips the cloud endpoint check that the run then applies after the purge.
- EVIDENCE: admission snapshot of `sidecar.ChatModel` at startup (fork_admission.go:91-101); purge before enqueue (internal/service/document/document_parse.go:160-178); run re-resolves from its own mode (runner.go:377-389).
- SCOPE: window procedure text only: stop (or keep from receiving parse requests) the api before the conf change, recreate ingestor and api, verify both modes, then resume; same in step 5.
- STATUS: VERIFIED

### F2. §2.3 rename: a checked-in cloud harness still mounts and preflights the old host file
- UNIT: §2.3 "rename the host file"; §3.2 step 5 teardown
- SEVERITY: Low (codex: Medium; downgraded: the enrichment lane's cloud mode is T3b scope per L4/F6, so the break is a loud preflight failure in a harness T3b will rework, not a silent fault)
- VERDICT: CHANGE
- REASON: The design states that after the API mount is removed "the chat file has no mount in any service", but the enrichment cloud harness binds it into the ingestor and requires it on the host; after `mv`, `p4_a2_cloud.sh arm` fails its key preflight and its override's `create_host_path: false` bind fails to start the ingestor. The enrichment lane's cloud key is `CHAT_KEY_FILE` (canonical_enrich.py:250,613) until T3b. Separately, step 5 stops/removes `chat-cloud-egress` but not the `ragflow-go-lab_cloud-chat`/`-uplink` networks, while the harness's setup preflight requires the network to be absent.
- EVIDENCE: `docs/develop/audits/vision_critical_path_20261018/artifact_enrichment/p4_a2/compose.ingestor-cloud.yml:12`; `.../p4_a2/p4_a2_cloud.sh:119` (network absent preflight), `:168` (host key preflight); `handover_r64_after_p4.md:13` (P5 reuses the harness). No reference in `scripts/`, `build.sh` or other compose files besides go-app.yml:125 and the go-egress.yml:135 comment the design already names.
- SCOPE: §2.3 decision text (either keep the chat file until T3b, or name the harness as retired/updated in the same commit); §3.2 step 5 (remove the window networks after detaching the ingestor, e.g. compose `down` of the egress profile, or state the lifecycle).
- STATUS: VERIFIED

### F3. §2.4 pins: P7-P10 cannot observe slot modes; P12 lacks an image slot; one cell missing; fixtures need ImageMode
- UNIT: §2.4
- SEVERITY: Medium
- VERDICT: CHANGE
- REASON: `admitResources` discards the resolved models and returns only a refusal string (admit.go:330-338), so "same slot modes as P3-P6" is not observable there: a mutant that passes `chat` instead of `image` on the figures branch survives unless the fixtures make the two modes give different verdicts (e.g. a stub URL that is valid with an image base that is not, or vice versa). P12 names only a TOC document, so it can pass with no image slot at all and does not pin "image stub needs no image key". Missing cell: `image_model: cloud` with an unresolvable image default (`imageUnresolvable`, runner.go:389) and no image key must parse without the key (the existing unresolved test, figure_test.go:118, runs in stub).
- EVIDENCE: admit.go:330-338; runner.go:382-391; figure_test.go:118.
- SCOPE: pin table rows P7-P10, P12, one new row; the gate list should add `./internal/ingestion/service/...` (P2's `newForkRunner` pin lives there; `./internal/server/...` covers `forkAdmissions`).
- Fixture defaults: the shared fixtures set only `ChatMode: "stub"` (`figureRunner`, figure_test.go:44; `admissionsFor`, admit_test.go:63). With `ImageMode` zero-valued, every figures test reaches `ChatEndpoint`'s default branch and fails. The design must say whether the fixtures set `ImageMode: "stub"` or the Runner/Admissions treat "" as stub (the constructors validate, the fixtures bypass them).
- STATUS: VERIFIED
- Existing-test set (question 2): the five cited lines (figure_test.go:198, 228, 264, 505, 520) are the full set that sets `ChatMode = cloud` to get a cloud image. Two of them also need a cloud chat and must keep `ChatMode = cloud`: figure_test.go:228 (asserts `chat.Mode == "cloud"` at :244, shared-row test from :212) and the chat half of the endpoint test around :505/:520 (from :483). Other `ChatMode = cloud` tests (toc_test, extras_test, enrich_test, enrichment_review_r1_test, abstain command_test) carry no figure slot and stay as they are.

### F4. §3.2 step 4: Q-B option 2 stop and Q-C scope are not in the procedure
- UNIT: §3.2 step 4, §5
- SEVERITY: Low (codex: Medium; downgraded, the approvals are still open and gate the run)
- VERDICT: CHANGE
- REASON: Step 4 says only "the approved run"; if Q-B is answered with option 2, the first Phase 8 document is the verification and the run must stop after it, and Q-C keeps the 19 chat documents out; neither appears as a step, so a runbook built from §3.2 could run past the check.
- EVIDENCE: T3A_DESIGN.md:167; t3_enum/ENUMERATION.md:239-255 (Q-B option 2, Q-C).
- SCOPE: one sentence in §3.2 step 4 naming both conditionals.
- STATUS: VERIFIED

### F5. §2.3: the API's chat-key mount is in the `api` service, not `x-app`
- UNIT: §2.3 (and §1 wording)
- SEVERITY: Low
- VERDICT: CHANGE (factual)
- REASON: `x-app`'s volumes have no key mount; the chat and rerank keys are in `services.api.volumes` (compose.go-app.yml:124-126). The fix location is the same line the design names (`:124` comment, `:125` mount), so only the label is wrong; an implementer editing the anchor would find nothing to remove.
- EVIDENCE: docker/compose.go-app.yml:29-43 (x-app volumes), :124-126 (api volumes).
- SCOPE: wording in §2.3.
- STATUS: VERIFIED

### F6. §2.3: reader list for CHAT_KEY_FILE is incomplete
- UNIT: §2.3 API-reader claim
- SEVERITY: Low
- VERDICT: CHANGE (wording; the conclusion holds)
- REASON: `chat_model_key` is also called by enrich (canonical_enrich.py:250,613) and abstain (canonical_abstain.py:86,251), not only parse/index; both are ingestor-side, so removing the API mount stays safe.
- EVIDENCE: see Impact checked.
- SCOPE: wording in §2.3.
- STATUS: VERIFIED

### F7. §3.1: the app compose header forbids the new override
- UNIT: §3.1
- SEVERITY: Low
- VERDICT: CHANGE
- REASON: `compose.go-app.yml:5-6` says "Never combine with other files, except docker/compose.go-app.q1e.yml"; the design adds `compose.go-app.image-cloud.yml` without amending that rule, so the window procedure contradicts the file it extends.
- EVIDENCE: docker/compose.go-app.yml:5-6.
- SCOPE: the header comment in the same commit as the override file.
- STATUS: VERIFIED

## Verified clean
- Q1: no other Go path resolves the figure slot (only `admitModels`' figures branch, via `run` and `admitResources`); `PrepareEnrich`/`VisualGraphInput` pass `imageDefault{}` with no figures; abstain resolves an image2text VLM slot through `ChatEndpoint` with `ChatMode`, which the design leaves on `chat_model` (no figures).
- Q1: no API-mode process reads `/run/secrets/chat-model-api-key` (query/probe: rerank key; answer: DB password; admit/validate: none; Go readers are ingestor-side).
- Q3: standing image-key mount under `image_model: stub` is never opened: Go reads it only when `models.image.Mode == cloud` (runner.go:384); sidecar `image_model_key("stub")` returns the placeholder (canonical_index.py:727-737); canonical mode's audit hook admits the path only via `CANONICAL_READS`.
- Q3 (codex's static reading of compose-go merge code, not rendered here): §3.1 override merges: compose normalises service `networks` lists to a map keyed by name (union, no duplicate), the base ingestor has no `extra_hosts`, and the override declares the external `cloud-chat` network. The design's own `docker compose config` gate stays.
- Q3: §3.2 ordering otherwise right: forwarder up before the ingestor joins its external network (the network only exists once the profile is up), conf change before recreating both services, probes before the run, reverse with probe.
- Q4: §0 facts checked: x-app `user: "0:1000"`, `cap_drop: [ALL]` (compose.go-app.yml:16-17); `image_model_key`/`chat_model_key` per-slot mode (canonical_index.py:644-656, 727-737); cache adapters only with a chat slot (canonical_index.py:891-895); `GptV4.describe`/`describe_with_prompt` send model, messages, extra_body only (cv_model.py:444-460), `OpenAI_APICV`/`OpenRouterCV` inherit (:766, :808); `CANONICAL_READS` at canonical_bootstrap.py:82, set for canonical mode at :365; ingestor never mounts the chat key (compose.go-app.yml:150-168). No factual error beyond F5.
- `ChatEndpoint` default-branch text and both constructors' validators exist where cited (chatmodel.go:554, fork_document.go:62-63, fork_admission.go:38-39); `ChatModel` default `stub` at fork_sidecar_config.go:368/380-383.

## Tests touched
None run (design review). Tests named: figure_test.go:118, :198, :212/:228/:244, :264, :483/:505/:520; internal/ingestion/service fork_lookahead_config_test.go; fork_admission_test.go.

## Verdict
APPROVE WITH CHANGES: F1 and F3 before the build brief (F3 changes the pin table and fixtures the implementer works from); F2 (rename vs harness, network teardown), F4-F7 are small text changes in the same revision.
