# Handover: artifact enrichment, slices S1–S4 done, S5 next (written 2026-11-01)

Supersedes `handover_r49_enrichment_s4.md` (its hard facts, constraints carried into S5 and standing constraints still
apply; only what changed is below).

## Hard facts (verified 2026-11-01)

- Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment`, HEAD `1f8d3db00`. **Nothing merged or
  deployed**; single-merge rule unchanged (S1–S5, one merge + one deploy in an operator-opened window).
- Reviewer: codex (`codex-code-reviewer`), working again since 2026-11-01. TIER complex = gpt-6-astra, regular =
  gpt-6.1-sol.
- Go tests: `cd /home/jo/rf/ragflow_go-enrich && LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision bash
  docker/go-lab-test.sh <pkgs>`; mutation overlay via `BUILDER_EXTRA="--mount type=bind,src=<mutated>,dst=/src/<path>,readonly"`
  (driver: S4 session scratchpad `mut/mutate.py`, pass `env=`).

## S4 (Go handler) state

| Commit | Content |
|---|---|
| `73b1c7d95` | design line: the sweep re-publishes a `lane.cause capped` row once the configured cap exceeds `cap_used` (replaces the N2 operator CLI re-queue); `cause` field on the row verdict |
| `6362d782b` | `fork_enrichment_decision` table, `SQLDecisionStore`, purge widened to enrichment rows + decisions (11 callers) |
| `fd3bd5b6b` | row create / supersede / publish |
| `ddeeb4690` | dispatch, claim, handler, `CallEnrich`/`EnrichRequest`, `ClassifyEnrichment`, `Models.Image2TextConfig` seam, config `fork_sidecar.enrichment_vlm_call_cap` (default 0) |
| `9c53b09ce` | sweep, cap-raise re-publish, backfill (`startForkEnrichmentBackfill` in the API, plan mode per PATCH) |
| `bbd10060d` | review r1 fixes F1–F8 (sweep keyset paging + cursor, stale 0.01 rows, supersede widened, backend before lane, lease-free eligibility, live settings generation) |
| `1f8d3db00` | review r2 fixes (stale queued row re-sent without a retry; cursor resumes inside a short page) |

Evidence: `artifact_enrichment/s4_mutation_log.md` (impact, shapes, mutations, deviations, r1/r2 sections). Full package
list 53 ok / 0 FAIL after r2 (main agent ran it). Reviews: codex r1 (complex) and r2 (regular), cap reached; reports in
the S4 session scratchpad `s4_review_r1.md`, `s4_review_r2.md`.

Remaining risk (operator decides at merge; listed in the log's r2 section and design §7):
- REGRESSION, recorded: **F6** a backfill that misses the 1 s lease, fails planning or is cancelled is lost (fork's
  settle re-sweep catches it; lab recovery = re-parse) — operator choice at merge: merge with the gap, or a "backfill
  pending" marker slice first (overturns Q5 "the sweep never plans"); `vlm_model_ref` residual (dataset pick changed
  between create and claim, same missing re-plan); F9 synchronous plan inside the PATCH WriteTimeout; deterministic
  setup failures burn 3 retries; R1-20 pass latency.
- PRE-EXISTING: broker MaxDeliver 16 on a 0.01 row (recovered by the stale rule).
- Not verified: new SQL on MySQL; any real `fork-enrich.v1` run (A1 first); API plan path at runtime.
- Until S5: `forkModels.Image2TextConfig` refuses every model, so a lane-model document ends `lane: unresolvable_model`.

## Next

1. S5 (Opus `implementer`, same worktree): real `Image2TextConfig` (IMAGE2TEXT bit, shares `ChatModelResolver.byID`
   internals, emits the `vlm_model_config` shape of r49 "Constraints"; plug into the S4 seam on `forkrun.Models`),
   chat-stub `adjudication` rule (`vision_sidecar/harness/chat_stub.py`; edited in the worktree only, which the lab
   does not mount live; lab-image tests mount the worktree read-only over `/sidecar` as in `s3_mutation_log.md`), plan refusal `artifact_enrichment` removal + regenerated golden refusal lists; pins P37, P43.
   Codex review TIER complex.
2. Merge + deploy (operator window): as r49 step 3, plus the F6 decision above.
3. A1/A2/A3 as r49; then visual graph.
