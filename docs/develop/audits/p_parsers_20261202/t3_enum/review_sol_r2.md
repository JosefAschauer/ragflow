# T3 enumeration review, round 2 (final; cap reached) — 2026-12-04

Reviewer: codex gpt-6.2-sol (profile: default), verified by the reviewer agent.
Scope: `git diff 8f74db9ba -- docs/develop/audits/p_parsers_20261202/t3_enum/` (246-line patch) plus the
untracked `t3_probe/` (two scripts, `output.txt`). Nothing was run against production; no secret was read
(the live conf was grepped for key names only). Codex left the tree unchanged (`git status --short`).

## Impact checked

CodeGraph initialized; Codex used `codegraph explore/impact/callers/callees/node`; the agent re-read each cited
line with sed.
- `picture.vision_llm_chunk` <- figure workers in `figure_parser.py` (`worker` :181, `process` :291, both
  `@timeout(30, 3)`), MinerU/Mistral/PDF parser paths. `LLMBundle.describe_with_prompt` (llm_service.py:394-406)
  -> `self.mdl.describe_with_prompt`; `OpenRouterCV` (cv_model.py:808) and `OpenAI_APICV` (:766, factory
  `["VLLM", "OpenAI-API-Compatible"]`) both inherit `GptV4.describe_with_prompt` (:451-460), selected through
  `TenantLLMService.model_instance`.
- Sidecar adapters: `install_figure_adapters` (canonical_bootstrap.py:550-558) -> `image_model_lookup`
  (canonical_index.py:768), `image_construction`, `figure_job` (canonical_bootstrap.py:435-453). None retries,
  sets `max_retries` or a client timeout.
- `artifact_enrichment_vlm_model_for_doc` (vision_rag.py:195-204), `is_artifact_enrichment_enabled_for_doc`
  (:149-171), `expected_artifact_enrichment_version` (:207-234).
- Go: `PrepareEnrich` (enrich.go:138-170) -> `ChatEndpoint` (chatmodel.go:541; also `admitModels`, abstain
  `resolveModel`); `finishedVerdict` (enrich_failure.go:398-418); `SweepCandidates`/`sweepEligible`
  (enrichment.go:575-690), `SweepRow` (:717-760), `cappedBelow` (:684-688). Cap: `EnrichmentVLMCallCap`
  (fork_sidecar_config.go:30-34, :385-390) -> fork_document.go:135 -> runner `VLMCallCap`.

## Findings

### R2-1
- UNIT: F5 (call path) and Q-B (cap)
- VERDICT: PASS on the path; FAIL (Low) on the cap wording
- REASON: The path and "no fork retry on describe" are right, so r1 R13 was wrong to nest both layers; but "3
  provider requests per figure" is 3 SDK attempts per figure per parse attempt, not an HTTP-send ceiling.
- EVIDENCE: picture.py:197 calls `describe_with_prompt` once; llm_service.py:400; cv_model.py:451-460 one
  `create`; the `LLM_MAX_RETRIES` loop is only in `Base.async_chat` (cv_model.py:305). `@timeout(30, 3)`
  (connection_utils.py:30-61) starts one thread and only re-waits. SDK: `DEFAULT_MAX_RETRIES = 2`
  (`.runtime/vision/site-packages/openai/_constants.py:10`) and `follow_redirects=True`
  (`_base_client.py:838`); a Codex offline MockTransport run produced 6 HTTP sends for one call under 307+500
  replies. The SDK also retries connection errors and timeouts, not only 408/409/429/5xx.
- SCOPE: F5 last two bullets and Q-B option 1 "Cap by construction": say "at most 3 SDK attempts (billed
  generations) per figure per parse attempt"; take the figure count from the fixture's stub run.

### R2-2
- UNIT: Section 2 probe / T3-18 (467 and 449)
- VERDICT: FAIL (Low)
- REASON: The probe counts every document in a dataset that names a lane model; the lane applies only to
  documents not opted out at document level that reach a candidate, so 467/449 are upper bounds.
- EVIDENCE: t3_probe.py:19-24 (counts `document` by `kb_id`, reads no document `parser_config`);
  vision_rag.py:169-170 (document-level opt-out wins). Arithmetic matches output.txt: 54+376+19=449 (447
  active), 18 for `d04c6b8c` (mimo per `../T1_DESIGN.md:70`).
- SCOPE: Label 467/449/18 as dataset-membership upper bounds in section 2, T3-18, F6 and Q-C.

### R2-3
- UNIT: F6 and Q-C (enrichment "re-runs without a re-parse, costs nothing twice")
- VERDICT: FAIL (Medium)
- REASON: The no-re-parse recovery yields real content only if the cap is raised while the lane runs in cloud
  mode; the lane follows `chat_model`, which L2 keeps on stub, and the expected version does not encode the mode,
  so a cap raised under stub settles the rows on stub answers that no later switch re-runs.
- EVIDENCE: enrich.go:156 (`ChatEndpoint(model, r.ChatMode, ...)` for the lane); chatmodel.go:543-547 (stub
  rewrites `APIBase`); vision_rag.py:225-229 (version = analysis + VLM version + model-id hash only);
  enrichment.go:741 (row closed done when the live version equals the expected one); enrichment.go:684-688,
  :727 (re-run only when `CapUsed < cap`). Also only a resolved lane model reaches `capped`: a refused model
  ends `LaneUnresolvableModel` (enrich.go:145-149, enrich_failure.go:412-416), which the capped kind does not
  select (enrichment.go:581). What the stub answers for a lane call was not observed.
- SCOPE: F6 second bullet and Q-C reason: state that the cap is raised only together with the lane's cloud mode
  (T3b), that this raise is itself a paid run (18 mimo documents) needing operator approval, and that the 449
  wait on production's `qwen-vl-server`.

### R2-4
- UNIT: Section 6.2 completeness (paid/production)
- VERDICT: FAIL (Medium)
- REASON: The paid Phase 8 image run itself has no approval item, though the parent decision requires a cost
  estimate confirmation before it starts, and Q-B option 2 and section 7 item 5 presume an "approved Phase 8 run".
- EVIDENCE: `../ENUMERATION.md:299-301` ("confirm once more with the cost estimate before the run starts");
  t3_enum/ENUMERATION.md:229-230 (Q-B option 2), :231-232 (Q-C asks scope only), :248 (only Q-B gates paid
  calls). The later enrichment cap raise (R2-3) is a second paid run with no item.
- SCOPE: Add the Phase 8 cost-estimate confirmation (or name where it is asked) to section 6.2 and say which
  approval unlocks each paid path (smoke, Phase 8, enrichment cap raise).

### R2-5
- UNIT: Stale references after the Q1..Q9 renumbering
- VERDICT: FAIL (Low)
- REASON: No `Q1`..`Q9` remains in the doc (the only hit, "T2 §13 Q4" at :115, is a T2 citation), but three
  references still point at the old structure.
- EVIDENCE: "F2, option b" at F3 (:155) and L4 (:205): the (a)/(b) labels lived in the deleted Q2, F2 defines
  no options. Header :4 "Designs come after the operator answers section 6" contradicts section 7 item 2
  "Without waiting". Outside the scoped delta: `docs/develop/go_migration_execution.md:3` ("nine operator
  questions open"), :12, :18-25 (Q1..Q8, enrichment "not counted yet").
- SCOPE: Reword the three in-doc references; update the ledger checkpoint in the same commit.

### R2-6
- UNIT: L4 vs L5 (D8 gap closure)
- VERDICT: FAIL (Low)
- REASON: L5 assigns the D8 closure to T3b's per-model form, but L4 (T3b scope) lists neither the D8 check nor
  whether the image slot also moves to per-model keys; if the image slot stays on the T3a file key, "closed
  once in T3b" does not cover the image lane.
- EVIDENCE: ENUMERATION.md:205-208 (L4 list), :209-213 (L5), :153-156 (F3), T3-5 row :113. L5, F3 and T3-5/T3-17
  are otherwise consistent with each other.
- SCOPE: L4: add the D8 presence check on every `admitDocuments` path and state the image slot's key source in
  T3b.

## Verified clean
- Lead/operator split matches the standing rule (memory `feedback_ask_fable_before_operator.md`): Q-A
  production key, Q-B paid run plus the `feedback_no_live_llm_testing` exception (2026-10-07), Q-C backfill
  scope, Q-D L28 which itself requires an explicit operator setting (`go_lab_rebase_prompt.md:516-521`); L1-L6
  are lead items.
- Dataset-only lane pick (vision_rag.py:195-204); cap default 0 (fork_sidecar_config.go:30-34) and the key
  absent from the live conf (key-name grep); capped row `progress = -1` with `CapUsed` (enrich_failure.go:412-417)
  re-run by the sweep once the cap exceeds it, no re-parse (enrichment.go:526-528, :581, :684-688, :727).
- Probe: `SET SESSION TRANSACTION READ ONLY`; only counts, names, booleans, `left(id,8)`; one distinct key hash
  over two rows on two instances (output.txt:2); both keys non-empty.
- Figure fan-out: 10 workers per figure-parser call (figure_parser.py:215, :234); no sidecar retry wrapper.

## Verdict
SHIP WITH FIXES (R2-3 and R2-4 before the operator message; R2-1, R2-2, R2-5, R2-6 wording).

Remaining risk: R2-1..R2-6 are documentation regressions or gaps introduced by this delta (new claims after
the probe and renumbering); the D8 re-parse gap is pre-existing and carried knowingly into T3a. Live OpenRouter
request counts and billing, and the stub's reply to an enrichment lane call, remain unobserved.

## Applied (lead, 2026-12-04)

All six findings were applied to `ENUMERATION.md`:
- R2-1: F5 and Q-B count SDK attempts per parse attempt; redirects can add HTTP sends; the figure count comes from
  the fixture's stub run.
- R2-2: the enrichment figures are upper bounds.
- R2-3: F6 states that the enrichment cap is raised only together with the lane's cloud mode, in T3b, and that the
  raise is a paid run.
- R2-4: Q-E maps each paid path to its approval (smoke Q-B, the Phase 8 cost confirmation, the cap raise with T3b).
- R2-5: the header and "option b" references are fixed; the ledger checkpoint is updated in the same commit.
- R2-6: L4 brings the image slot and the D8 presence check into T3b.

The review cap is reached. Remaining risk, as the reviewer recorded it:
- The D8 re-parse gap is pre-existing and knowingly carried into T3a (L5).
- Live OpenRouter request counts, billing, and the stub's reply to an enrichment lane call remain unobserved.
