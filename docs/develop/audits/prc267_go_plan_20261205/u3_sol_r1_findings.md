# P-RC267 U3 design, sol r1 findings (2026-12-06)

Reviewer: codex gpt-6.2-sol (profile: default; binary `~/.codex/packages/app-server-daemon/releases/0.174.0-x86_64-unknown-linux-musl/bin/codex`, `-s read-only`, exit 0). Every Codex finding was re-checked against the code by the Claude reviewer agent; F-items marked "agent" were found in that check.

Scope: `u3_design.md` r1 at `prc267/go` `9be53fa9b` (code identical to `57ad77b26`: `git diff --stat 57ad77b26 HEAD` touches only the design). Trial vendor files ignored.

## Impact checked

Agent (run from the worktree):
- `codegraph impact` forkTask 16, ArmBuild 18, rearmRow 18, settingsGenerationOf 21, EnrichmentVerdict 141, VisualGraphInput (struct) 90, AbstainExportAttempt 7: all match design §0. `forkrun.Output` is ambiguous by bare name in the CLI (not re-counted; Codex resolved it with `--file`).
- `codegraph callers` rearmRow (prod: `Create` only), settingsGenerationOf (`Finish` `enrichment_run.go:206`, `release` `enrichment_hold.go:50`), ArmBuild (prod: `snapshot` `fork_visual_graph.go:397` only), VisualGraphInput (prod: service `VisualGraph`, `snapshot`), EnrichmentRows.Create (prod: `createEnrichmentRow` `fork_enrichment.go:35`, `queueSource` `enrichment.go:953`), AbstainExportAttempt (prod: `exportDocument` `command.go:285`).
- Store fakes confirmed: `fakeStore.Profile` `runner_test.go:178`, `recordingStore.Profile` `record_manual_test.go:87`.
- Literal cross-checks (grep, not reachability): `Store.Profile|.Profile(` (5 prod sites: runner.go:303, enrichment.go:901, visualgraph.go:102, enrich.go:112, admit.go:235, plus abstain command.go:160 on its own interface); `SettingsGeneration` field assignments (8 prod sites, all R1-R5 or verdict copies); `qdrant.VisionName(` (5 U3 sites + 4 left to U5/U6/U10); `forkindex.Attempt{` / `forkindex.New(` (5 literals + tool); non-test `entity.Task{` literals (ledger runner.go:437, enrichment.go:254, marker enrichment_marker.go:66, vg due/purging/build visual_graph_ledger.go:143/191/313, memory memory_message_service.go:311); `"chunk_ids"` verdict writers (all other writers decode and re-encode the verdict, so a new struct field survives); `*.json` containing `"doc_enabled"` (none, so no golden serializes `forkindex.Attempt`).

Codex: ran `codegraph callers|impact|node` on VisionName, Store.Profile/SQLStore.Profile/ForkProfileDAO.Get, settingsGenerationOf/SettingsGeneration/CurrentGeneration/checkSettingsGeneration, Run/run/indexRange/visionAttempt/CreateLedger/forkrun.Output/forkPipelineResult, Queue/queueSource/planRequest/Create/rearmRow/EnrichmentVerdict/DecodeEnrichmentVerdict, Finish/SweepRow/release, VisualGraphInput/VisualGraph/snapshot/ArmBuild/writeBuild/EndBuild, forkindex.Attempt/IndexAttempt/EnrichAttempt/newGateway/initVision/initEnrichment/initVisualGraph, AbstainExportAttempt/AbstainExport/AbstainAB/exportDocument/readKB, forkTask, buildMemoryTaskRecords/insertMemoryTask/CreateWithTask, enrichmentRulesVersion. Proposed symbols (ProfileSnapshot, GetWithVisionGeneration, Generations, generationsOf) do not exist yet, as expected.

## Findings

### F1 (should-fix): two generation handoffs have no pin (Codex 1 + agent)
- UNIT: U3. VERDICT: should-fix. VERIFIED.
- REASON: (a) Run → `Output`: P17 checks only that the pointer is non-nil, and P4 feeds `createEnrichmentRow` a supplied `Output`. A mutant that sets `&zero` at `runner.go:448` while the ledger carries R1 survives every pin. (b) VG sweep → `ArmBuild`: P9 is a dao pin of the parameter, P14 pins only the read-name set. A mutant passing 0 or `kb.VisionGeneration` at `fork_visual_graph.go:397` survives. Neither PLAN §4 U3 cell ("the stamp equals the dataset value for G1, G2 and G5") is covered end to end.
- EVIDENCE: `internal/ingestion/forkrun/runner.go:448`; `internal/ingestion/service/fork_visual_graph.go:397` `dao.ArmBuild(ctx, tx, kbID, token, time.Now().UnixMilli(), owner)`; design §4 P4, P9, P14, P17.
- SCOPE: P17 asserts `*out.VisionGeneration == N` from a real run at N != 0 with the KB decoy at M. Add a service pin on `newVGFixture` (`fork_visual_graph_test.go`): R3 at gN, KB decoy gM, armed build row column == N on create and on re-arm, and the builder input carries N.

### F2 (should-fix): P12 does not require the gateway to accept gN (Codex 2)
- UNIT: U3. VERDICT: should-fix. VERIFIED.
- REASON: if `initVision` still hard-codes 0 (`visiongateway.go:59`), "the gateway refuses a gM name" passes, because it refuses everything that is not g0. A dropped copy in the `forkindex.Attempt` literal at `sidecar.go:512` is also not seen.
- EVIDENCE: `internal/ingestion/forkindex/visiongateway.go:59-64`; `internal/ingestion/forkrun/sidecar.go:512`; design §4 P12.
- SCOPE: P12 drives the real `IndexAttempt` → `newGateway` at N != 0, requires `initVision` to accept the gN name, and requires it to refuse gM and g0. The same accept-gN assertion is needed in P13 (`enrich.go:303` literal → `initVision`/`initEnrichment`) and P14 (`visualgraph.go:195` literal).

### F3 (should-fix): the INNER JOIN breaks the existing requeue/release fixtures (Codex 3)
- UNIT: U3. VERDICT: should-fix. VERIFIED.
- REASON: §1 makes a missing knowledgebase row the "no fork profile" error in `generationsOf`. `enrichmentMySQL` migrates and seeds no `knowledgebase`, and `sweepDB` seeds only the profile. Every Finish-requeue and release test that reaches `generationsOf` (including the three MySQL integration files that §5 names) will fail during setup, not on the behaviour it tests. §5 does not mention the fixture change.
- EVIDENCE: `internal/ingestion/forkrun/enrichment_mysql_integration_test.go:23-46`; `internal/ingestion/forkrun/enrichment_test.go:320-338`; design §1 (`Generations`, "A missing knowledgebase row gives the same error").
- SCOPE: §5 or §4 states that the fixtures seed a matching `knowledgebase` row. P2 keeps an explicit absent-KB case.

### F4 (should-fix): C1 and C4 move cells out of the operator-approved PLAN rows (Codex 4)
- UNIT: U3. VERDICT: should-fix. VERIFIED.
- REASON: `PLAN.md:418` (U3 row: "The backfill also puts the value in its plan request", "`forkTask` key") and `PLAN.md:455` (pin "A gN backfill sends gN in its plan request") still assign both to U3. Measured against D3 and D4 the clarifications are sound: the plan scope is closed, and there is no deploy between units. But as written, U3's exit check against PLAN §4 fails, and U4's obligation lives only in `u3_design.md`. This changes an approved plan, so the caller decides who amends PLAN: the lead, or the operator if a deviation from r3c needs approval.
- EVIDENCE: `docs/develop/audits/prc267_go_plan_20261205/PLAN.md:418,455`; design §2 C1, C4.
- SCOPE: PLAN §3/§4 rows U3 and U4, or a recorded amendment, in the same commit as the design.

### F5 (note): line references drifted (Codex 6 + agent)
- UNIT: U3. VERDICT: note. VERIFIED.
- REASON / EVIDENCE: R1 `runner.go:300` is a `}`; the `Store.Profile` call is at `:303` (PLAN has the same stale 300). `PrepareEnrich`'s read is at `enrich.go:112`, not 110. The G1 literal is at `runner.go:437-438` with `CreateLedger` at `:440`, not 441-445. The G5 create is at `visual_graph_ledger.go:313-314`, not 323. `:342` (exhausted) and `:348` (re-arm) are correct. In `createEnrichmentRow` the verdict literal is at `fork_enrichment.go:33` and `Create` at `:35`. In the tool, `DisallowUnknownFields` is at `main.go:67`.
- SCOPE: the design's line references only.

### F6 (note): "the forkrun visual-graph attempt" names no type (agent)
- UNIT: U3. VERDICT: note. VERIFIED.
- REASON: forkrun has no vg attempt struct. `forkindex.Attempt` is built directly from `VisualGraphInput` at `internal/ingestion/forkrun/visualgraph.go:195`. Without this, the implementer may invent a type.
- SCOPE: design §1 "Carriers" wording.

### F7 (note): the sidecar abstain export reads no vision collection (Codex 5 + agent)
- UNIT: U3. VERDICT: note. VERIFIED on the working-tree vendor.
- REASON: `canonical_abstain.py:318-331` runs `load_ordered_chunks_for_enrichment` (`artifact_enrichment.py:136-204`, which searches only `search.index_name(tenant_id)`, at `:159-181`) and `abstain_candidates_for_labelling` (`:978`). The vendored file builds `vision_index_name` only at `:1546`, `:1767` and `:1884`, and export reaches none of them. Go's `visionReadName` on the abstain gateway therefore has no reader on the export path. P15 pins a value that nothing consumes at runtime, and the U4 "add a slot if denied" check can be closed with this evidence. Re-check once the step-4 vendor is committed (this read used the uncommitted trial vendor tree). G1's text also says "no ... lock", but `export` takes the dataset's artifact lock (`internal/forkeval/abstain/command.go:167`, `TryLockArtifact`). The conclusion stands (no settings fence), but the sentence should say "no settings fence, tenant lock or run lease".
- SCOPE: design §1 G1 text and the U4 obligation wording. P15 may stay as a cheap guard.

### F8 (note): P19 resolves to "recorded", so the tool key has no pin (agent)
- UNIT: U3. VERDICT: note. VERIFIED.
- REASON: `tools/golabforkindex/` holds only `main.go`, with no tests. Under `DisallowUnknownFields` (`main.go:67`), a wrong or missing JSON tag on `Attempt.VisionGeneration` makes every config that carries the key fail to load, and no pin catches it.
- SCOPE: a decode pin in `internal/ingestion/forkindex` (unmarshal `{"vision_generation":N}` with `DisallowUnknownFields` into `Attempt`).

### F9 (note, SUSPECTED): C3's premise names only U7
- UNIT: U3. VERDICT: note. SUSPECTED.
- REASON: C3 says that before U7 there is no bump, "so such a row is at g0". PLAN U10 (`PLAN.md:425`) imports `knowledgebase.vision_generation` and maps task rows. Suppose an imported enrichment row carries a verdict without the key while the imported dataset is at N >= 1. It decodes to 0, and its settings_generation still matches, because no lab bump happened. The D1 fence then does not catch it, and enrich names g0. I did not verify whether U10 imports enrichment verdicts.
- SCOPE: C3 text: make it binding on U10 (imported enrichment verdicts either carry the key or are re-armed).

## Verified clean
- Scope 1, sites: the D2 reader/refresher list is complete. The 8 production `SettingsGeneration` assignments map to R1 (`runner.go:448,492`), R2 (`enrichment.go:953`), R3 (`visualgraph.go:121`), R4 (`enrichment_run.go:210`), R5 (`enrichment_hold.go:58`), verdict copies (`enrich.go:212`, `fork_enrichment.go:33`), or fence comparisons. The five U3 name sites and the four left to U5/U6/U10 match §1. The five `forkindex.Attempt` literals and the tool match §0. The task-row writers G1/G2/G5 match §1. The markers and the vg due/purging rows stay at the default. The memory row (G6) is `memory_message_service.go:311`.
- Scope 2, D2 one-statement rule: `ProfileSnapshot` and `Generations` each read both values in one JOINed statement. The document→kb pluck in `generationsOf` is a separate statement, but `kb_id` is immutable. Keeping `Store.Profile` for `PrepareEnrich`, admit and abstain leaves no unpaired name: enrich names come only from the verdict (P13), admit names nothing, and abstain is the stated fenceless exception (F7). Verdict rewrites (`Claim`, `updateRow`, `writeTerminal`, `PublishUnpublished`, legacy migration, `HandBack`) decode and re-encode, so they preserve the pair.
- Scope 3: C2 and C3 break no D1-D7 decision. C1 and C4 are sound against D3 and D4 but need the PLAN reconciliation in F4. G1 is sound, see F7.
- No golden or recorded JSON serializes `forkindex.Attempt` (no `"doc_enabled"` in any `*.json`), so "U3 changes no golden" holds for the new key.

## Tree state after the run
- `git status --short` in the worktree: the tracked files are unchanged. A new untracked `.serena/` directory (cache/, memories/, project.yml) appeared during the Codex run; it was not present before. It was not deleted. Do not stage it.

## Overall verdict
APPROVE WITH CHANGES. F1-F4 are should-fix (pin strength, the test-fixture consequence, PLAN reconciliation); F5-F9 are notes. Nothing is blocking.
