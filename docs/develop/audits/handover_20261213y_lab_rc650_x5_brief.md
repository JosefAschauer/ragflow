# Handover 2026-12-13y (lab session): X5 brief and gate written, Terra r1 folded; next: X5 implementer

This replaces 13x. The next free register number is **RC-724** (none added in 13y). The 12c rules still apply:
scripted steps; `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13y: day 1, ok);
Sonnet for coding agents; Terra for round-1 reviews; round-2 reviews go to Neon.

## State

| Unit | Where | State |
|---|---|---|
| X5 brief | `audits/rc650_x5_implementer_brief.md` | written 13y; Terra r1 `rc650_x5_brief_review_terra_r1.md` ACCEPT-WITH-EDITS (Codex graded REJECT; the agent re-graded after verifying), folded. No second brief round |
| X5 gate | `scripted_steps_20261212/x5_gate.sh` | base dry run green (`CHECK_NAMES=0`): 4 unit packages whole, `ingestion/task` integration whole on qdrant-go (2 pre-existing SKIPs, no `QD_SKIP`). 30 mutants, same ids in brief and gate |
| X5 worktree | `/home/jo/rf/ragflow_go-rc650x5`, branch `rc650/x5` at `3c53e14a40` | created by the lead, codegraph indexed, anchors 52/52 |
| X5 implementer | not started | **next** |
| X2b | not started | as 13t |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X5 and X7 |

## 13y lead corrections (in the brief, after the table's round cap; unreviewed except by Terra's brief pass)

- L1: `openForkCompileSlot` creates (replaces) and returns a close that deletes by pointer identity. Cause: `releaseTask`
  (`ingestion_service.go:970`, inside `executeTaskWithHeartbeat`) runs before the handler's defers, so after a lost
  lease a same-process redelivery can create its slot before the old defer runs. L1b: `COMPILE-NO-SLOT` log.
- L2: `forkCompileVectorSize` for step 3 and the MAP store (C2 builds the store itself, never `putWikiActiveStates`).
- L3: `forkCompileDocument` seam in `fork_document.go`; D12 by a panicking fake, no test hook in production code.
- L4: compile-on-source mutant is killed by the inventory pin X1P2. L5: commits A (C1, C6, P512, P514) and B.
- `tk-lease-swallowed` dropped (equivalent: a lost lease cancels ctx with its cause).

## Next

1. Launch the `implementer` agent (Sonnet per the 12-12 rule; Opus if the operator prefers for this concurrency-heavy
   unit) on the brief, worktree as above. Its brief opens with the hard-facts block already in the brief file; point it at
   the file, do not paraphrase.
2. After the implementer: X5 diff review, **complex tier**, answering Q-X5-1..5 plus L1 (slot identity, create
   replaces). This is the first reviewer to see the 13x mechanism.
3. **X3 DONE list gains:** a deploy-time check that `wikiMapVectorSizeResolver` resolves for a lab fork dataset's
   `embd_id` (table §2.14 #8); a failure there is F1 at every compile.
4. X2b in parallel. Optional runtime checks of RC-720/RC-722 still open.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged). `AGENTS.md` holds the operator's change and
  stays unstaged.
- Worktrees removable as in 13t: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x9`,
  `/home/jo/rf/ragflow_go-rc710`. `-rc650x3` and `-rc650x5` wait.
- Terra r1 run: Codex's codegraph calls failed in its sandbox (`SQLITE_CANTOPEN`); the reviewing agent ran codegraph
  itself. The agent wrote the findings file by heredoc (no Write tool). Raw output was in the session scratchpad.
- Operator told (13y): the brief rests on a table whose round 2 was a folded, lead-verified REJECT; L1-L5 came after
  the cap.
