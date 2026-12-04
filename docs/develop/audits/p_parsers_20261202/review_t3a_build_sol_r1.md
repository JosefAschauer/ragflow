# T3a build review, sol r1

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0, read-only, serena disabled; findings verified by Claude against the code.
Scope: `git diff bdc179666..01082ffaa` in /home/jo/rf/ragflow_go-t3a. Raw Codex log: /tmp/ragflow-go-codex-review-t3a.out.
Tree after Codex: unchanged (only untracked .codegraph/ and review files).

## Impact checked (codegraph CLI, worktree index)
- admitModels: run (runner.go:381), admitResources (admit.go:334), PrepareEnrich (enrich.go:134), VisualGraphInput (visualgraph.go:115), TestExtrasAndTOCResolveTheEffectiveID.
- ChatEndpoint: admitModels TOC/extras/figures (runner.go:796, 814, 837), PrepareEnrich VLM lane (enrich.go:156), abstain resolveModel (command.go:405), tests.
- RequireImageKey: Runner.run only (runner.go:389), keyed on models.image.Mode.
- newForkRunner: Ingestor.forkRunner (fork_document.go:51, lazy once), two constructor tests. Only production Runner literal: fork_document.go:133.
- forkAdmissions: startForkAdmission (fork_admission.go:61) <- startServer; TestForkAdmissionWiring. Only production Admissions literal: fork_admission.go:95.
- endpointModes: Runner.endpointModes from run, PrepareEnrich, VisualGraphInput; admitResources builds it directly (admit.go:333).
- Abstain Commands carries ChatMode only and resolves only a chat slot: unaffected.

## Findings

| # | UNIT | Sev | VERDICT | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| 1 | Existing pin A8 (Q4) | Low | Weakened | A8 moved from `ChatMode=cloud` to `ImageMode=cloud` (as the design 2.4 prescribed), so no test any more runs `chat_model: cloud` with a figure-only plan (no TOC, no extras) and no chat key; the `(plan.TOC \|\| plan.LLMExtras)` half of runner.go:657 lost its only killer. | figure_test.go:261-272 (was `runner.ChatMode = cloud` at bdc179666); remaining chat-cloud tests all have TOC/extras: toc_test.go:316-336, extras_test.go:159, figure_test.go:231, :513, image_mode_test.go:163 | Add a sub-case to A8 (or P12b) with `ChatMode=cloud`, `ImageMode=cloud`, absent chat key, figure-only plan, expecting success; test only | Verified |
| 2 | P2 acceptance half | Low | Incomplete | The `cloud` case of both constructor tests only asserts "error is not the exact invalid-mode text"; the runner fixture then stops at the child_sample_interval check, so a cloud rejection with any other text stays green. | fork_image_model_config_test.go:16-31; fork_document.go:72-74; fork_admission_test.go:141-160 | Optional: assert the cloud error is the next expected one (child_sample_interval / manifest read); tests only | Verified |
| 3 | P11 "chat key never read" | Low | Partial | P11 varies the chat key's presence and always gets the image-key refusal, which shows the chat key does not stand in, but nothing observes that the chat key file is not opened; under chat stub requireChatKey is structurally unreachable (runner.go:657), so the gap is only against a hypothetical read-and-discard. | figure_test.go:194-210; runner.go:657, 388-391 | Optional; no production change | Verified (coverage note) |

Dropped after verification: Codex's P7-P10 "no combined-verdict probe" item. The split is a recorded deviation with rationale (t3a_build_report.md:62, :163), admitResources passes the verdict fields through unchanged in this diff, and the failure scenario (dropping FigureDescription when extras are present) is not a code path the diff touches.

## Q1-Q4
1. Yes. run and admitResources use modes.image for the figure slot (runner.go:837) and modes.chat for TOC and extras (:796, :814); PrepareEnrich's VLM lane stays on r.ChatMode (enrich.go:156, 162, 224, pinned by P13); VisualGraphInput requests no chat-shaped slot. No enrichment outcome change, so rulesVersion 4 with a re-recorded digest stands.
2. Yes. newForkRunner (fork_document.go:65-67) and startForkAdmission (fork_admission.go:41-43) both refuse values other than stub/cloud, including an explicit "" (both after their own enabled checks, as for chat_model); an absent key defaults to stub independently of chat_model (fork_sidecar_config.go:373, 389-391; P1 test). newForkRunner is lazy, so the refusal surfaces at the first fork document, same as chat_model (pre-existing behaviour).
3. Mostly. P1, P2 refusal half, P3-P6, P7-P10 (split probes with flip controls), P12, P12b, P13, P14 and the sidecar pin observe their cells. Gaps: findings 2 and 3, and the known M7 wiring gap (no unit pin for `ImageMode: sidecar.ImageModel` in newForkRunner).
4. One: A8 (finding 1), weakened by the design's own instruction. Other updates (A6/P11, A7, TestEndpointRefusedBeforeThePurge per-lane mode, fixtures gaining ImageMode: stub) are updates, not weakenings.

Compose/template: Codex rendered both compose configurations; the override adds cloud-chat and the openrouter.ai host mapping to the ingestor only and leaves api/admin unchanged. No correctness defect seen (egress reach is the separate astra pass).

## Verdict
APPROVE WITH CHANGES (finding 1 is a cheap test-only fix; 2 and 3 optional).
