# Handover: artifact enrichment, design done, implement next (written 2026-10-30 ~23:30 UTC)

Supersedes `handover_r47_enrichment_design.md`.

## Hard facts (verified 2026-10-30)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. The "Ragflow Prod fixes" session works
  on **production** (`ragflow_p1`) and commits to `docs/develop/production_bug_register.md` here: `git diff` before
  staging; leave RC-40/41/45 entries to it.
- Restarts safe until ~2026-10-31 08:30 UTC. Codex out of credits until ~2026-11-01: **Grok is the reviewer** (recipe in
  memory `reference_grok_readonly_reviewer.md`; working brief and allow-list: `ae_design_brief_r2.md` in the r47 session
  scratchpad `/tmp/claude-1000/-home-jo-rf-ragflow-go/910c3224-565d-420e-9c09-06167099c897/scratchpad/`). Use Fable
  actively (`Agent(model: "fable")`, the advisor). Claude weekly limit was nearly spent at handover.
- `localhost:6333` is **production** Qdrant; lab Qdrant `qdrant-go` at 172.20.0.2. Deployed lab binary `3dd3ee43…`.
- Fork: RC-40 + RC-41 `3269f0be9`, RC-45 `44c78de3e` (inv 210; register `9e3aabfcb`); none deployed; RC-41 and RC-45
  go live together. Lab re-vendor scope (separate slice): RC-42, RC-40 (+`checkPayloadIndex`), RC-41, RC-45.

## State

- Design `artifact_enrichment/design.md` r2 (`329806c36` + sequencing note), reviews `review_design_r1.md`,
  `review_design_r2.md` with verification logs; review cap reached. Remaining risk classed in design §7.
- Stated assumption (main agent, reversible): proceed to implementation with the §7 gaps recorded, since every item is
  bounded by a pin or acceptance A1 and the operator pre-authorized planned steps. Not an operator decision.

## Next

1. `git worktree add /home/jo/rf/ragflow_go-enrich -b feat/lab-enrichment` (never `isolation: worktree`), then
   `codegraph init /home/jo/rf/ragflow_go-enrich`.
2. Slices, each an `implementer` agent (`model: "fable"`) with the hard-facts block, the design sections and §4.1 pin
   cells it owns, `codegraph impact` first, mutation log per pin; each its own commit + Grok review (≤ 2 rounds):
   - S2 gateway (first, long pole): `Enrichment`/`DryRun` attempt, retrieve + payload set/delete routes, check
     branches, `/enrichment/*`, `/objects/exists`, version write as an injected callback; P13–P31, P50–P54, P57,
     P62–P63, P17/P49.
   - S1 schema/plan: entity column, `resetDocumentForRun`, copier manifest text, `PlanResult.enrichment`; P1–P3,
     P35–P36 (refusal removal deferred to S5).
   - S3 sidecar `fork-enrich.v1`: P38–P48, P51, P58–P59 (VLM pins on a local fake endpoint).
   - S4 Go handler: row create/publish, dispatch, claim/resume, sweep, backfill, purge widening, decisions table;
     P4–P12, P32–P34, P55–P56, P60–P61. Before S4, settle in one design line: can recording `vlm_call_cap` on the row and
     letting the sweep re-publish a `lane: capped` row when the configured cap exceeds it replace the N2 operator
     re-queue (no new write surface)?
   - S5 `Image2TextConfig`, chat-stub `adjudication` rule, plan refusal removal; P37, P43.
3. **One merge + one deploy** after S1–S5 pass (0 active ingestion first; backup; help per mode; log scan). Deploy in a
   restart window only once A1 can follow.
4. Acceptance A1 (throwaway, lane off), A2 (VLM sample under cap; cloud only with operator OK), A3 (TCM estimate first).
5. Then visual graph (re-vendor RC-42 `0251d7dee`, own enumeration).

## Standing constraints

No paid or live LLM turn outside D26; `python3 -B`; no host pytest over `vision_sidecar/` (named files only); 0 active
ingestion before a merge touching `vision_sidecar/`; never touch `ragflow_p1` or its containers (read-only probes under
`timeout`); never push; commit reviewed work without asking; never `pkill -f` a pattern in your own command line.
