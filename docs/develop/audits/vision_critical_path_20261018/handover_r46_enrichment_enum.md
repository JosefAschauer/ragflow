# Handover: artifact enrichment enumeration under review (written 2026-10-30 20:40 UTC)

Supersedes `handover_r45_after_epub.md`.

## Hard facts (verified 2026-10-30)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. **Another session works on the lab in
  parallel** and commits to `docs/develop/production_bug_register.md` (and may touch lab code): `git diff` before
  staging, stage only your own files, never chain commit after Edits.
- Operator 2026-10-30 ~20:35 UTC: **restarts are safe for 12 h** (until ~2026-10-31 08:30 UTC); work the best-practice
  way without asking (operator mostly away); Claude weekly limit low until ~02:00 UTC, Fable ~50 % left: use Fable
  as advisor when it helps.
- Deployed binary unchanged since r45 (`3dd3ee43…`).
- **EPUB acceptance PASSED** (22/0, `nonpdf_ingestion/acceptance/acceptance.md`, `fe67d1810`, `3c22622ce`). Run 1's
  no-LLM gate was too strict: `use_raptor`/`use_graphrag` true is the fork's create default and not a parse gate
  (operator: indexing never autoruns); the plan refusal reads `raptor.do_raptor`.
- Operator decisions D25/D26 (`decisions.md`, `f14ae01f8`): remove the plan refusals `artifact_enrichment` and
  `visual_graph` by running both as the fork's settle-time follow-up tasks in the lab (sidecar runs fork code, Go the
  only applier); enrichment first; skipping the follow-ups is rejected as a standing state. The enrichment VLM lane may
  run live at acceptance only: scripted responses for pins/unit tiers, small sample first, call/token estimate before
  the full TCM run, hard caps per run. The fork has **no** VLM call cap and re-queues failures with no backoff: the lab
  needs both bounds.
- RC-42 is fixed in the fork (`0251d7dee`, register commit `f1a00ae58` by the other session): visual graph's re-vendor
  can follow enrichment.
- Lab TCM copy (`415b04a62bad11f1b4cf95d41b044d0b`): `artifact_enrichment_enabled` and `visual_graph_enabled` true,
  `artifact_enrichment_vlm_model` `62812a38b00c11f1b27127838a5dd4f4` (in `fork_dataset_profile.parser_config`).
- The agent session may run lab-data acceptance scripts itself now (it ran `epub_accept.sh`, which inserts a
  temporary `api_token`); keep the `acc0f5e4` throwaway pattern and clean up.

## State

- `artifact_enrichment/enumeration.md` (`0fc9190f4`): fork trigger/run/readers/VLM/purge, lab gaps (no follow-up
  hook or queue; gateway refuses group upserts, new vision ids, deletes of earlier points and payload set/delete; no
  Redis in the sidecar; no VLM slot), 10 open questions. Explorer raw notes:
  `/tmp/claude-1000/-home-jo-rf-ragflow-go/06978451-191a-47ad-9111-c048e03e2561/scratchpad/enum_fork_ae.md`.
- Review r1 by Grok: two runs aborted on denied commands (`rtk read`, then `python3`); the third run (brief now lists
  the only allowed commands) writes to
  `/tmp/claude-1000/-home-jo-rf-ragflow-go/06978451-191a-47ad-9111-c048e03e2561/scratchpad/ae_enum_review_r1.md`
  (brief `ae_enum_brief.md` beside it). If it also aborted (file < 2 KB), do not retry Grok a fourth time: review the
  enumeration with the `codex-code-reviewer` agent (TIER complex) or a Fable advisor pass.

## Next

1. Read the review; verify every finding against the code; amend `enumeration.md`; copy the review into
   `artifact_enrichment/review_enumeration_r1.md`; commit.
2. Design (`artifact_enrichment/design.md`, TIER complex): answer the 10 open questions (task carrier, sidecar
   mode, gateway attempt kind and its writer list, single-flight/fences without Redis, version column, VLM slot + cap +
   stop-on-error + decisions cache, display panel inventory, re-queue bound, loader fields, heading prefix). Review
   (Grok until 2026-10-31, then codex by tier), max two rounds.
3. Implement in a worktree `/home/jo/rf/ragflow_go-enrich` (`codegraph init` it), pins mutation-checked; deploy
   within the restart window if ready (0 active ingestion first; backup; help per mode; log scan).
4. Acceptance: throwaway dataset first (no VLM), then the VLM lane on a small sample under caps, then the TCM estimate.
5. Then visual graph (re-vendor RC-42 fix `0251d7dee`, own enumeration).

## Standing constraints

No paid or live LLM turn outside D26's terms; `python3 -B` always; no host pytest over `vision_sidecar/`; 0 active
ingestion **before** a merge that touches `vision_sidecar/` (the main checkout is live-mounted); never touch
`ragflow_p1` or its containers (read-only probes fine, under `timeout`); never push; commit reviewed work without
asking. Grok recipe: `reference_grok_readonly_reviewer.md` (allow `rtk read`, forbid python in the brief).
