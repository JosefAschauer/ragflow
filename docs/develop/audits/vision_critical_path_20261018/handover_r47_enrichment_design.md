# Handover: artifact enrichment design under review (written 2026-10-30 ~22:30 UTC)

Supersedes `handover_r46_enrichment_enum.md`.

## Hard facts (verified 2026-10-30)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. The other Claude session
  ("Ragflow Prod fixes") works on **production** (`ragflow_p1`), not on the lab; it commits to
  `docs/develop/production_bug_register.md` here: `git diff` before staging, stage only your own files, and leave the
  RC-40/41/45 entries to it.
- Operator: restarts are safe until ~2026-10-31 08:30 UTC; work without asking. Codex is out of credits until
  ~2026-11-01 00:00 UTC: **Grok is the reviewer**. Use Fable actively (`Agent(model: "fable")` for drafts and
  verification, the advisor for judgment calls) in both sessions.
- `localhost:6333` is **production** Qdrant. Lab Qdrant: `qdrant-go` at its container IP (172.20.0.2). Lab MySQL:
  `docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go'`.
- Deployed binary unchanged since r45 (`3dd3ee43…`).
- Fork RC-40 + RC-41 committed in `ragflow_p1` `3269f0be9` (RC-41 not deployed, blocked on RC-45). RC-45 (fork
  `_sync_progress` purges a parsed doc on a per-doc non-ingestion -1 row) is in the register (`e30ceb228`); its fork
  design is in progress in the prod session. Re-vendor after RC-45 lands: RC-40 needs `checkPayloadIndex` widened.

## State

- Enumeration amended after Grok review r1 (`artifact_enrichment/enumeration.md`, `review_enumeration_r1.md`,
  `d4be4d389`). Open question 9 answered (EPUB chunks carry no ordinals, fork parity).
- Design draft r0 (`artifact_enrichment/design.md`, `0ce61e13b`), drafted by a Fable agent and edited by the main
  agent. Ledger `task` row + NATS type `fork_enrichment`; sidecar mode `fork-enrich.v1` running
  `_run_artifact_enrichment` unmodified; gateway attempt kind `Enrichment` (W1-W13); Go-owned version stamp; VLM slot
  with per-run cap (default 0) + stop-on-error; bounded re-queue; RC-45 pin P12; acceptance A0-A3 per D26. Heading
  prefix is off on the TCM copy (read), so the Q10 refusal does not fire there.
- Grok design review r1 running; output
  `/tmp/claude-1000/-home-jo-rf-ragflow-go/910c3224-565d-420e-9c09-06167099c897/scratchpad/ae_design_review_r1.md`
  (brief `ae_design_brief_r1.md` beside it). If it aborted (< 2 KB), check the last command it tried, widen the allow
  list or brief, and re-run once.

## Next

1. Verify every review finding against the code (an explorer or Fable verification pass), amend `design.md`, copy the
   review to `artifact_enrichment/review_design_r1.md`, commit. Round 2 only if needed (cap: two rounds).
2. Implement in a worktree `/home/jo/rf/ragflow_go-enrich` (`codegraph init` it); pins from design §4 with the
   mutation log; deploy within the restart window if ready (0 active ingestion first; backup; help per mode; log scan).
3. Acceptance A1 (throwaway, no VLM), A2 (VLM sample under cap, cloud only with operator OK), A3 (TCM estimate first).
4. Then visual graph (re-vendor RC-42 fix `0251d7dee`, own enumeration).

## Standing constraints

No paid or live LLM turn outside D26's terms; `python3 -B` always; no host pytest over `vision_sidecar/`; 0 active
ingestion **before** a merge that touches `vision_sidecar/` (the main checkout is live-mounted); never touch
`ragflow_p1` or its containers (read-only probes fine, under `timeout`); never push; commit reviewed work without
asking. Grok recipe: memory `reference_grok_readonly_reviewer.md` (allow both plain and `rtk` forms, incl. `rtk read`).
Never `pkill -f` a pattern that occurs in your own command line.
