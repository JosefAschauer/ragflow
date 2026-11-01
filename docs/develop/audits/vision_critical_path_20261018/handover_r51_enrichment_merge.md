# Handover: artifact enrichment S1–S5 done, merge + deploy next (written 2026-11-01)

Supersedes `handover_r50_enrichment_s5.md` (its hard facts and r49's constraints and standing constraints still apply;
only what changed is below).

## Hard facts (verified 2026-11-01)

- Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment`, HEAD `bdc92e8f8`. All five slices done and
  codex-reviewed. **Nothing merged or deployed.** Single merge + single deploy (design G1): the plan-refusal removal
  is the live switch because `vision_sidecar/` is bind-mounted into the lab.
- Web tests in the worktree need `web/node_modules` symlinked from `/home/jo/rf/ragflow_go-d24a/web/node_modules`
  (removed again after use); run jest suites with `--runInBand`.

## S5 state

| Commit | Content |
|---|---|
| `22cec8144` | `ChatModelResolver.Image2TextConfig` (shares `byID` via a lane: bit, model_type, noun); P37; fork oracle `testdata/image2text_resolution_cases.json` |
| `c080459e5` | chat-stub `adjudication` rule (locator JSON, before the hash lookup; keyed beats unkeyed; `fail` by `member_ids`); P41–P43 through the stub in strict mode |
| `d5084c695` | plan refusal `artifact_enrichment` removed; golden, plan/admit tests, CANONICAL.md, rebase prompt, dead web refusal note |
| `84d667f06` | S5 log |
| `dd309670d` | review r1 fixes: F1 a row-decided lane-model refusal runs the fork's unresolvable path (`vlm_unresolvable: true`, shared golden `go_enrich_request_lane_unresolvable.json`; 0 candidates stamps, else groups + no stamp, `unresolvable_model`); F2 store-read errors retry (`ErrVLMModelRefused` only for row decisions); F3 web `artifact_heading_prefix` note |
| `bdc92e8f8` | review r2 Low fix (main agent): dialog flag precedence = fork's (doc Off wins, else dataset value, else doc) |

Evidence: `artifact_enrichment/s5_mutation_log.md` (impact, shapes, mutants, r1/r2). Implementer runs: Go 53 ok /
0 FAIL; sidecar host 139 OK; lab image enrich+stub 80, plan 46, admit 13 OK; vendor verify true; mutants 22/24 (two
covered survivors) + 14/14 (r1); web 3 suites 30 passed after r2 (main agent ran), tsc 205 = baseline. Reviews:
codex gpt-6-astra r1 + r2 (cap reached), session scratchpad
`/tmp/claude-1000/-home-jo-rf-ragflow-go/cebe6756-ba42-4c9a-8031-f79bd5a1d91e/scratchpad/s5_review_r{1,2}.md`.

Remaining risk (operator decides at merge, with S4's list in `s4_mutation_log.md` r2 section):
- F6 (S4, REGRESSION, open operator decision): a backfill that misses the 1 s lease, fails planning or is cancelled
  is lost — merge with the gap, or a "backfill pending" marker slice first.
- PRE-EXISTING: any `lane_failed` with errors 0 and not capped is labelled `unresolvable_model` (label only).
- PRE-EXISTING: lane gate enforced only in the sidecar's `check_inputs`.
- Lab deviations (joined tenants, `api_key_payload`, legacy tenant_llm ids) take the fork's unresolvable path.
- Not verified: new SQL and the resolver on MySQL; any real `fork-enrich.v1` run; API plan path at runtime.
- Unrelated stale doc: `docs/develop/go_lab_rebase_prompt.md:1793` still says the backfill has "no lab queue" (stale
  since S4) — fix in the merge.

## Register (added 2026-11-01, `a00ed6c14`, `28975b2db`)

RC-46..RC-52 with solutions (fork defects from the enrichment/EPUB/F-SET-4 docs; code-read, not observed). Lab
relevance: RC-46/47/48/51 are already handled by the lab design; **RC-49 (EPUB image drops) is live in the lab's
vendored parser** — fix it in the lab before the EPUB acceptance/TCM re-parses that should carry images; RC-50/52
latent in the lab (RC-52: check the Go instance-update route). Solutions are unreviewed drafts: a codex review
before any implementation.

## Next

1. Operator: F6 decision and a restart window.
2. Merge + deploy as r49 step 3: entrypoint `--migrate` (creates the column), 0 active ingestion, backup, help per
   mode, log scan (`byte drift|traceback|panic`), smoke one retrieval per test dataset; run `rebase-invariant-verifier`
   after the merge.
3. A1 (throwaway, lane off; scan sidecar stderr for `canonical: <code>`), A2 (VLM sample under cap, cloud only with
   operator OK), A3 (TCM estimate via `vlm_dry_run` first).
4. Register, can run while waiting for the window (does not touch the enrichment worktree): codex review (TIER
   regular) of the RC-46..RC-52 solutions in `production_bug_register.md`; then the RC-49 lab fix (EPUB parser +
   `naive.py` + `tokenize_chunks_with_images`, own worktree, vendored-change record, pins per the entry) before any
   EPUB re-parse that should carry images; check RC-52 against the Go instance-update route. Production fixes stay
   with the "Ragflow Prod fixes" session (`git diff` the register before staging — it edits it live).
5. Then visual graph.
6. Every session end: grep the session's docs for fork-side findings ("pre-existing", "the fork …") and register them
   (memory `feedback_register_sweep_each_session.md`).
