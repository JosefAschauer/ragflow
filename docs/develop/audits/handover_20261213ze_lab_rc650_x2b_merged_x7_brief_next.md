# Handover 2026-12-13ze (lab session): X2b merged; next: X7 gate, anchors and brief

This replaces 13zd. The next free register number is **RC-730**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13ze start: day 1, ok, 0 of 16.7);
- Sonnet for coding agents;
- Terra or Astra for round-1 reviews; round-2 reviews go to Neon.

## State

| Unit | Where | State |
|---|---|---|
| X2b | merged into the spike as `68f7443fde` (`--no-ff`, branch `rc650/x2b` at `e3abf0fa64`) | **Done.** Terra r1 diff review (`rc650_x2b_review_terra_r1.md`, commit `5718e54e86`): SHIP, no defect, three NITs recorded (see below). Before the merge the lead ran the X1 inventory pins on the X2b worktree: `TestRC650X1P2_SiteInventory`, `P1_ViewRouting` and `P5_ViewSurface` all PASS, `ok ragflow/internal/engine` (log `build-wp17/rc650x2b-evidence/engine_x1p.log`) |
| X7 | table `audits/rc650_x7_cell_table.md` (r2 folded, round cap); worktree `/home/jo/rf/ragflow_go-rc650x7`, branch `rc650/x7` at `f879595af8` (no code) | **Next: write `x7_gate.sh`, `rc650x7_anchors.txt` and the X7 brief, then get a Terra r1 brief review with narrow questions (as X5 and X9 had), then a Sonnet implementer.** K11 has had no review since its rewrite, so the risk stays binding. The harness facts below were gathered this session |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X7 |

## X2b review NITs (recorded, not fixed)

- F1: `GetWikiAlteration` reads the fork profile twice, at `service.go:1519` and inside `ReadCompileBindings`. If the
  profile is deleted between the two reads, one response shows every involved document as Removed. The route is
  read-only. No fix.
- F2 (**register candidate, not yet verified by the lead**): if one bound template fails to load, the compile fails
  the whole document. The Terra reviewer cites `fork_compile_run.go:120-126`. The reviewer also says the X2 binding
  does not tenant-filter templates inside a group. So a group holding a valid wiki template and a foreign or invalid
  template would count as eligible but never compile. X2's group read is tenant-filtered (`rc650_x2_review_terra_r1.md`,
  "Verified clean"). Before registering, check whether a template whose `group_id` points at a tenant's group can
  belong to another tenant, and whether `GetTemplate` rejects it.
- F3: test only. The P10 chunk pin accepts any batch size from 501 to 1000. Optional.

## X7 harness facts (lead-read this session, worktree at `f879595af8`)

- **One runner gives Qdrant and MySQL together.** `wp17run.sh mysql` runs `docker/go-lab-mysql-it.sh` under the
  `.unit.lock`. That script sets `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private` (the same internal network as
  `qdrant-go`) and prepends `--name …_run -e FORKQUERY_TEST_MYSQL_DSN -e FORKQUERY_TEST_MYSQL_DB -e
  RAGFLOW_GO_TAGS=integration` to the caller's `BUILDER_EXTRA`. So `BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e
  U7IT_RUN=$QRUN -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e
  QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_<12-24 a-z0-9>" WT=$WT bash $RUN mysql -v ./internal/service/document/`
  should run the whole `service/document` integration tier with both services. **Not yet proven: the base dry run must
  show `--- PASS` (not SKIP) for R1, R2, F1c and R8b.**
- **Env gates of the existing pins.**
  - R1 and F1c skip without `U7IT_QDRANT_URL`/`U7IT_RUN`
    (`rc649_cleanup_qdrant_integration_test.go:84`, `rc649_delete_fence_integration_test.go:45`).
  - R2 skips without `QDRANT_CONFORMANCE_ENDPOINT`/`_PREFIX`. It fatals unless the endpoint is exactly
    `http://qdrant-go:6333` (the name, not the IP) and the prefix matches `^ragflow_conformance_([a-z0-9]{12,24})$`
    (`:34`, `:164-170`). Its collection is `ragflow_<prefix minus "ragflow_">_rc649r2`, so the sweep needs a pattern
    for `ragflow_conformance_<p>*` as well as the `u7it` ones.
  - F1c and R8b call `mysqltest.Open`, which skips without `FORKQUERY_TEST_MYSQL_DSN`.
- **The gate must require named PASS lines** for the cited pins R1, R2, F1c and R8b, as well as the P7 cells. `x5_gate.sh`
  only fails on SKIPs of its own cells, so in this package a silent SKIP of an existing pin would pass there.
- **Mutant tiers.** Use three prefixes: a unit one for `service/document`, an integration one for `service/document`
  (qdrant + mysql runner), and `en` for `engine` (X1P2). X5 split the same package the same way with `tk`/`tq`.
- **BASE.** Set the gate's `BASE` to the HEAD that `wt_setup.sh` prints after it fast-forwards `rc650/x7` onto the
  spike (now `68f7443fde`+), not `f879595af8`. Otherwise X2b's files fall into X7's scope check.
- **Test callers of the re-signatured helpers** (`grep` on `_test.go`):
  - `sweepDocumentChunks`, `loadDocumentRowIDs`, `deleteDocumentRows`, `loadAvailabilityToggleChunkIDs` and
    `deleteDocumentGeneratedChunks` have none.
  - `documentKnowledgeCompileTypes` has two (`document_test.go:3938`, `:3994`); its signature does not change (C2).
  - `updateDocumentChunkAvailability` has one (`document_test.go:3914`).
  
  So no existing test file needs a signature edit.
- **Still to check before the brief says "existing pins green unchanged"** (advisor point 1). C1/K6 adds a
  `forkprofile.Of(ctx, dao.DB, …)` read wherever the handles differ, that is on every router-based test (R1, F1c, R7,
  F1d, N1b and any `service/document` test whose `docEngine` is the router). Check per entry (re-parse, delete,
  toggle): does the fixture migrate `fork_dataset_profile`, where does `dao.DB` point, and what fork mode is set?
  `Of` probably returns nil when the profile table has no row, but a missing table is an error, which is the X2b brief
  error repeated. Every test file that must change goes into the gate allowlist and the brief by name.
- **K11 checkability** (advisor point 3). In the brief's hard facts, list every type assertion on the engine along the
  re-parse, delete, toggle and reset paths, `forkrun` included (`engineVision` at `forkrun/purge.go:75` and
  `indexedChunkProbe` in `checkRename` are known; enumerate the rest with codegraph and grep for `.(` on `docEngine` or
  the engine). Then `recRouter` forwards a closed list. Name K11 in the "Challenge the brief" clause, and make it the
  narrow question of the X7 diff review.
- **C10 TSV rows.** The brief lists the final rows. Read the `compile_sites_test.go` key format (`:100-113`, `:391`)
  first.
- Templates: `scripted_steps_20261212/x5_gate.sh` (package keys, `pins_check`, `MUT_CELLS`, qdrant sweep),
  `u5_gate.sh` (the `service/document` package naming), `x2b_gate.sh` (the `mysql` subcommand),
  `wt_setup.sh`. Write the three files with Write, not with shell.

## State notes

- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged). The operator's `AGENTS.md` change
  stays unstaged. Codex's review run left an untracked `.serena/` in `/home/jo/rf/ragflow_go-rc650x2b` (never staged).
- Removable worktrees (merged): `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x4`, `-rc650x5`, `-rc650x9`.
  Keep `-rc650x3` and `-rc650x7`.
- Session 13ze cost: about 20 turns. X2b review: Terra, 60.6k Codex tokens, 129 s agent wall time.
