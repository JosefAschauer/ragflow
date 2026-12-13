# Handover 2026-12-13z (lab session): X5 implemented, diff review r1 folded; next: X5 review round 2 (Neon)

This replaces 13y. The next free register number is **RC-724** (none added in 13z). The 12c rules still apply:
scripted steps; `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13z: day 1, ok);
Sonnet for coding agents; Terra/Astra for round-1 reviews; **round-2 reviews go to Neon**.

## State

| Unit | Where | State |
|---|---|---|
| X5 code | `/home/jo/rf/ragflow_go-rc650x5`, branch `rc650/x5`: A `343196d25f`, B `a308b0a8f8`, C `99d45108bd` (base `3c53e14a40`) | implemented by a Sonnet implementer. The gate is green: unit tk/sv/kc/en `ok`, qdrant `ok` (2 pre-existing SKIPs); those runs are implementer-reported. Mutants: the lead re-ran them, 30/30 at B and 34/34 at C (see the line below). |
| X5 review r1 | `audits/rc650_x5_diff_review_r1.md` | complex tier, Codex gpt-6-astra + reviewing agent: ACCEPT-WITH-EDITS, no BLOCKER, Q-X5-1..6 PASS. F4 (MAJOR, a regression from B: `NewIDs` survived DONE, so a panic after DONE let the recover's discard delete the DONE document's rows) lead-verified at `ingestion_service.go:1114-1138`/`:1357`. F1-F3 missing pins. All folded in C per `audits/rc650_x5_fix_r1_brief.md` |
| X5 review r2 | not started | **next**: Neon, scoped to commit C plus the F1 replacement below. Round cap: this is the last round |
| X2b | not started | as 13t |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X5 and X7. DONE list gains the deploy-time `wikiMapVectorSizeResolver` check (13y #3) |

Lead mutant re-run at C (13z): `ok   step=mutants 34/34 killed by every listed cell`, exit 0, worktree clean after.

## Deviations to carry (for the r2 reviewer and the operator)

- **F1 pinned by identity, not by a driven lease loss.** `forkrun.RunLeaseTTL`/`RunLeaseRenew` are consts
  (`forkrun/lease.go:28-29`, lead-verified), so `renew: false` cannot lose the lease within a test. The cell asserts
  that `slot.leaseCtx.Done()` is not the task root's done channel (kills `sv-slot-root-ctx`). A real lease-loss handler
  cell needs a `forkrun` seam: outside the X5 allowlist. Open: is the identity pin enough (r2 question)?
- **F2 user-stop.** The handler stop site (A1c) returns without cancelling the task ctx, so the detached-ctx assertion
  lives in the helper cell with a really cancelled ctx.
- **No build-error RED for the original tk/sv pins** (written together with the code). The mutants are the substitute.
  F4's RED was captured (`rc650_x5_test.go:390: ... the DONE document's row new-1 was deleted`).
- **Trailers** say Claude Sonnet 5.5 (the actual author model), not the brief's Opus 5.5.
- MAP version-cache rows (`wiki_map_cache:<doc>`) stay outside the record: r1 Q-X5-6 PASS (content-addressed, hidden,
  insert-only, never read as live).

## Next

1. X5 review round 2 on Neon (`reference_agy_neon_headless_review.md`): `git show 99d45108bd`; questions are the F4 clear
   placement (any panic path between `completeTask` and the clear?), whether the F1 identity pin suffices, and the F3
   structure cells. Then the operator decides between merging with recorded gaps and continuing (round cap).
2. Merge X5 into the spike after r2, then X7, then X3.
3. X2b in parallel.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (main checkout, unchanged). An untracked `.serena/`
  appeared in the X5 worktree during the Codex review run (Serena MCP start-up). Never stage it; remove with the worktree.
- `AGENTS.md` holds the operator's change and stays unstaged.
- Worktree cleanup as 13y; `-rc650x3` and `-rc650x5` wait.
- Codex in its sandbox could not open the worktree's codegraph index before a `codegraph sync`; run `codegraph sync`
  in a worktree after the implementer's commits, before briefing a reviewer.
