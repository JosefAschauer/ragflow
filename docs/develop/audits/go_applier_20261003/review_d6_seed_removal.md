# Review: D6 seed removal (uncommitted diff on spike/go-qdrant-rc1, HEAD 6c078b93b)

Reviewer: codex gpt-6.1-sol (profile: default)
Findings verified against the code and extended in-model (#2-#6). Codex's test executions are Codex-reported, not reproduced here.
Scope: `git diff` (7 files) + untracked `d6_evidence/ocr-language-parity.md`. Patch: /tmp/ragflow-go-review.patch.
Codex left the tracked tree unchanged. An untracked `d6_evidence/prod-oracle-config.md` (mtime 20:10, titled "read-only, rf-mysql-1 rag_flow") appeared during the run, apparently from the main session; it is out of scope here, but note that d6-real-server-evidence.md:103 and gate_d6_plan_v3.1.md:55 record production MySQL as outside the operator decision.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | vision_sidecar/test_canonical.py:602-606 | The "seeds no RNG" pin catches only seed 0: it compares the post-isolate draw with the seed-0 draw. `random.seed(1)` / `numpy.random.seed(1)` (or any other constant) in `isolate()` passes. Codex reports running the script with seed(1) injected: exit 0 (not reproduced; the defect stands by inspection). | Preferred: in the test process snapshot `random.getstate()` and `numpy.random.get_state()` before `isolate()`, call it, assert both unchanged - deterministic, catches any seed value and any RNG draw in `isolate()`; it imports NumPy before `isolate()` in the test only (BLAS env order matters in the real sidecar, not here). Alternative: two subprocesses, assert post-isolate draws differ. Mutation-test with seed(0) and seed(1); `vision_sidecar/` is bind-mounted live as `/sidecar` in the ingestor, so do it with no ingest job active. | VERIFIED |
| 2 | Low | docs/develop/go_migration_execution.md:96-97 | "L22 now pins that `isolate()` seeds no RNG" is stronger than the test (#1). The rebase prompt (go_lab_rebase_prompt.md:535) states it correctly ("with 0"). | Fix #1, or narrow the ledger wording to the pin's real reach. | VERIFIED |
| 3 | Medium (process) | docs/develop/audits/go_applier_20261003/d6_evidence/ocr-language-parity.md:2,22-23 | The probe ran code inside production container `ragflow_test` (`docker exec -i ragflow_test ... python`, 9 tesseract runs). The recorded operator boundary (.claude/CLAUDE.md "Boundary": never touch ragflow_p1's containers; session brief 2026-10-06: only read-only production Qdrant reads for the D6 oracle) does not cover executing in `ragflow_test`. No authorization is recorded in the repo. Effects were in-memory (memfd inputs, tesseract stdin/stdout per vendor ocr_language.py:357-366, `-B`), so no data change is evident. | Record the operator's authorization for this probe in the evidence file and ledger, or ask for acknowledgement; do not repeat without it. | VERIFIED (action); authorization SUSPECTED absent (may exist in-session) |
| 4 | Low | docs/develop/go_lab_rebase_prompt.md:532 | "Seeding `random` and NumPy made the lab output deterministic" generalises from O1 only, three pairs (experiments §7:204: "O2 was not re-recorded"). | "made O1's DeepDOC output identical across three pairs". | VERIFIED |
| 5 | Low | d6-real-server-evidence.md:87-89; fork_defects_for_production.md:50-51; deepdoc-variance-experiments.md:204 | "The two mechanisms of F-D6-2 account for the variance": the experiment seeded the process-global RNGs, which shows the variance comes from consumers of `random`/NumPy's global RNG. In the vendored fork path those consumers are exactly the F-D6-2 sites (grep: pdf_parser.py:928,956,1692,1762; rag/nlp/__init__.py:364; somark_parser.py:322 jitter is off-path), but third-party libraries drawing from the same RNGs are not excluded. The inference is reasonable; the wording states it as shown. | Add "the F-D6-2 sites are the only consumers in the vendored fork path; other in-process consumers are not excluded". | VERIFIED (text); causal gap SUSPECTED-minor |
| 7 | Low | docs/develop/go_migration_execution.md:99-100 | "the same 21 language packs": the evidence list of 21 includes `osd` (orientation/script detection), so 20 languages + osd. | "the same 21 tessdata entries". | VERIFIED |
| 6 | Low | docs/develop/go_migration_execution.md:100-102 | "`resolve_ocr_language` on O1" - the probe used O1's first 12 pages (`to_page=12`; images rendered at 72 dpi), per ocr-language-parity.md:2. | "on O1's first 12 pages". | VERIFIED |

## Verified clean

- canonical_bootstrap.py: `random.seed(0)` and `import random` removed; no remaining `random` reference in canonical_bootstrap.py or canonical.py. Not hashed in manifest.json.
- No stale operational seed claim in vision_sidecar/CANONICAL.md, README.md, docs/develop/rfc_go_vision_seam.md, or manifest. Remaining "seeded" mentions (d6-real-server-evidence.md:70-71, :98; experiments §2-§5) are historical records of runs that did happen, correctly labelled with 05e6f6022.
- Pin flake risk: entropy-seeded draw equals the seed-0 draw with probability ~2^-53; no flake. Test is LAB_RUNTIME-gated, consistent with neighbouring tests and AGENTS.md (no external service).
- Doc claims vs §7 evidence: three pairs SELF-CONSISTENT (49/49 chunks and objects), three cross-pair chunk comparisons 49/49; "shares not separated", "O2 not re-recorded", "Latin script only", DeepDOC rows UNRESOLVED are all stated. (Cross-pair comparison covered chunks, not objects; "six recordings, one output" is fair for chunks.)
- OCR parity numbers match the evidence: 585/585 distributions, tesseract 5.3.4, 21 identical tessdata, ocr_language.py sha prefix equal, identical en/Latin results for native and image-only inputs.
- Lab probe mounts (`--volumes-from ragflow-go-app-ingestor-1`): no /home/jo/rf/ragflow_p1 path among the ingestor's mounts (docker inspect).
- Classification as workaround and removal follow the operator rule recorded in .claude/session_brief_2026-10-06.md.

## Tests touched

- vision_sidecar/test_canonical.py::ResourceLimitTests::test_isolate_sets_no_address_space_limit_raises_oom_score_and_seeds_no_rng (renamed and rewritten). Codex reports the boundary suite at 32 passed, 1 skipped (not reproduced here); `git diff --check` clean.

## Verdict

SHIP WITH FIXES: strengthen the pin (#1) and its ledger wording (#2); record or obtain authorization for the production probe (#3); tighten wording #4-#7.

# Round 2 (fix-round re-review, 2026-10-06)

Reviewer: codex gpt-6.1-sol (profile: default)
Codex findings verified against the files; the production-config cross-check (lab scenario config vs production) and the bind-mount/reflog reads were reproduced in-model. Scope: uncommitted `git diff` (7 files) + untracked `d6_evidence/ocr-language-parity.md` and `d6_evidence/prod-oracle-config.md`. Codex left the tree unchanged. No tests were run (vision_sidecar is live-mounted); the main session's mutation results (seed(0), seed(1), random.random(), numpy seed(0)/seed(1) each fail; clean 32 OK, 1 skipped) are taken as reported, not reproduced.

## Round-1 findings

| # | Status | Evidence |
|---|---|---|
| 1 | RESOLVED | test_canonical.py:597-605 pickles `random.getstate()` and `numpy.random.get_state()` before `isolate()` and asserts both equal after: any seed value, entropy reseed, or draw on either global RNG is caught. Importing NumPy before `isolate()` affects only BLAS thread init in this subprocess, which the test does not assert; the real sidecar order is unchanged. Pickle comparison of the legacy RandomState tuple is deterministic within one process. |
| 2 | RESOLVED | go_migration_execution.md:97-98 "L22 now pins that `isolate()` leaves both global RNG states unchanged" matches the test. |
| 3 | RESOLVED (authorization recorded) | Operator statement recorded at ocr-language-parity.md:2, prod-oracle-config.md:2, d6-real-server-evidence.md:105, go_migration_execution.md:105. Residual inventory contradiction: R2-2. |
| 4 | RESOLVED | go_lab_rebase_prompt.md:532-533 "made O1's DeepDOC output identical across three recording pairs". |
| 5 | PARTIAL | Qualified at d6-real-server-evidence.md:89-92, fork_defects_for_production.md:51-52, experiments §7, ledger 95-96; the open-items summary (R2-1) still says "both mechanisms". |
| 6 | RESOLVED | go_migration_execution.md:101-102 "on O1's first 12 pages". |
| 7 | RESOLVED | go_migration_execution.md:100 "21 tessdata entries (20 languages and `osd`)"; evidence line 6 matches. |

## New / remaining findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | Low | d6-real-server-evidence.md:170 | Open item 2 says the source is shown on O1 as "fork defect F-D6-2, both mechanisms"; the joint seeding of §7 neither separates the two sites nor excludes other global-RNG consumers, which the record itself states at :89-92. | "source shown on O1: global-RNG draws (the F-D6-2 sites on the vendored path; shares not separated)". | VERIFIED |
| R2-2 | Low | d6-real-server-evidence.md:15-16 | The access inventory still says "Production was touched only by the operator-approved read-only Qdrant reads", contradicted by the production MySQL SELECT (prod-oracle-config.md), the `docker exec ragflow_test ... python` OCR probe (ocr-language-parity.md:17) and the `docker inspect` bind-mount read (prod-oracle-config.md:22) now recorded in the same record. gate_d6_plan_v3.1.md:37,55 and .claude/session_brief_2026-10-06.md:17 keep the narrower boundary without a superseded note. Note the OCR probe executed code in the production container (in memory, no writes evidenced); that it falls under "read only of prod" is the session's reading of the operator statement, so state it as such. | List every production access (Qdrant scroll/count, MySQL SELECT, container inspect, in-memory exec probe) with the 2026-10-06 authorization; mark the plan's boundary sentence superseded. | VERIFIED |
| R2-3 | Low | d6-real-server-evidence.md:109-110 | "The lab runs used the scenario configs, so the chunk-size and context settings differ" holds for O1 only. Lab scenario config = fork-naive-defaults.json (`chunk_token_num` 512, `table_context_size` 0, `image_context_size` 0) + O2 `pages` (gate_d6_plan_v3.1.md:82); production O2 is 512/0/0 (prod-oracle-config.md:11). A reader may attribute O2 DeepDOC differences to config. | "For O1 the chunk size (513 vs 512), table/image context (60 vs 0), TOC (on vs refused) and task size (121 vs 64) differ; O2's chunk size and context match, its vision is on in production and refused in the lab." | VERIFIED |

## Verified clean

- New Production-oracles paragraph (d6-real-server-evidence.md:104-111) vs prod-oracle-config.md: O1 = b30afb88 (Docling, `task_page_size` 121, one task [0,38) = pages 1-38, `chunk_token_num` 513, `toc_extraction` true, table/image context 60, no vision key); O2 = a01897d8 (DeepDOC, `enable_vision_rag` true, 59 tasks over 0-708 with span 12, 512, contexts 0). IDs match gate_d6_plan_v3.1.md O1/O2. "Confirms the layout inferences" is accurate (record :124-126: O1 matches Docling, O2 DeepDOC). Document `update_date` equals the last task completion for both docs, so the stored parser_config was not edited after indexing.
- Production code revision: `ragflow_test` bind-mounts `/home/jo/rf/ragflow_p1` at `/ragflow-src` (docker inspect, read-only) and the tree's reflog starts with the 2026-09-03 clone; "revision stays unknown" is correctly stated.
- No overclaim of KB-level config: the paragraph reports document parser_config only; KB-level keys (plan :47-49, D6-3) remain unread and are not claimed.
- canonical_bootstrap.py: no `random` reference left; seed removal consistent with rebase prompt L22, ledger, fork_defects and experiments §7.

## Tests touched

- vision_sidecar/test_canonical.py::ResourceLimitTests::test_isolate_sets_no_address_space_limit_raises_oom_score_and_seeds_no_rng (rewritten to state-snapshot form). Not run here; mutation results as reported by the main session.

## Verdict

SHIP WITH FIXES: three Low documentation corrections (R2-1 to R2-3). No code defect; the round-1 Medium items (#1, #3) are resolved.
