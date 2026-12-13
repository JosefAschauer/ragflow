# Handover 2026-12-13zg (lab session): X7 merged; next: the X3 cutover

This replaces 13zf. The next free register number is **RC-731**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13zg: day 1, ok);
- Sonnet for coding agents;
- Terra or Astra for round-1 reviews; round-2 reviews go to Neon.

## State

| Unit | Where | State |
|---|---|---|
| X7 | `rc650/x7` `d811ebed58`, merged `--no-ff` into the spike as `2620d80abd` | **Done.** Sonnet implementer: gate green (unit sd/en, `it` on mysql + qdrant-go, 28/28 mutants; 3 pre-existing validator SKIPs). The lead re-ran the gate's `go` step: ok. Astra r1 diff review (K11/L1, L8, `sameEngine`): SHIP-WITH-FIXES, Q1-Q3 clean, F1 registered as **RC-730** (class C), commit `3926f41511`. Review: `audits/rc650_x7_review_astra_r1.md` |
| X3 | `rc650/x3` `9f6c2f99fc` (review r1 folded) | **Next.** `git merge-tree` against the spike: CLEAN. It changes `vision_sidecar/` (`canonical_bootstrap.py`, `canonical_plan.py`, `CANONICAL.md`, two tests) plus `go_lab_rebase_prompt.md`. The sidecar is bind-mounted live: check that no ingestion task is RUNNING, then cut over (stop the lab app containers, `merge --no-ff`, start them; `feedback_spawn_child_live_cutover.md`). No `manifest.json` change, so no vendor recreate. After the merge: run the sidecar checks (`vision_sidecar/README.md` "Offline boundary checks"; named files, never pytest over the whole dir; `python3 -B`), smoke one retrieval per test dataset, and scan the api/ingestor logs for `byte drift\|traceback\|panic` |

## Not verified for X7 (recorded gaps, binding on the next step that touches them)

- The integration tier of the other packages that call `NewQdrantEngineForIntegration` (12 callers, nil fence; the
  signature is unchanged and it now delegates to `NewQdrantEngineForIntegrationFenced`).
- The binary help of the changed modes (only tests were built). Run it with the next lab binary build.

## Brief challenges from the X7 implementer (for the next brief)

- Step 9's `git checkout -- .` in the fixed command list wiped uncommitted pin edits once: fix the list before the
  next unit (commit or WIP before the mutant writer).
- L6 "as in clearParseResults" is imprecise: `clearParseResults` returns before bump 2 when neither store exists,
  while `Reset` bumps unconditionally.
- Table P7.6 "Purge not called" is stale against L8. As the table wrote it, the pin could not fail (the delete failed
  on every attempt), so it now fails once per armed attempt.

## Closed this session

- **X2b F2: not a register entry.** The group read is tenant-filtered (`forkprofile/compile_binding.go:136-138`).
  Both template writers stamp the group's own `tenantID` (`service/compilation_template_group_service.go:447-451`,
  `:576-580`). `UpdateGroup` loads the group tenant-scoped (`:179`). The owner migration and the user delete move or
  delete both tables together (`dao/resource_user_id_migration.go:51-52`, `service/user_delete.go:1309-1310`). So no
  writer can place another tenant's template in a tenant's valid group.

## State notes

- `.serena/project.yml` md5 in the main checkout: `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged). The X7 worktree copy
  differs (untracked, never staged).
- The operator's `AGENTS.md` change stays unstaged.
- Removable merged worktrees: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x4`, `-rc650x5`, `-rc650x9`,
  and now `-rc650x7`. Keep `-rc650x3` until it is merged.
- Session 13zg cost: about 20 turns, about $10. Sonnet implementer: 341k agent tokens, 116 tool uses, 46 min. Astra
  review: 115k agent tokens, 39 tool uses, 9 min.
