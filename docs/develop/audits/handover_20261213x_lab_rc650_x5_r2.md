# Handover 2026-12-13x (lab session): X5 table round 2 (Neon) folded; round cap reached

This replaces 13w. The next free register number is **RC-724** (none added in 13x). The 12c rules still apply:
scripted steps; `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13x: day 1, ok);
Sonnet for coding agents; Terra for round-1 reviews; round-2 reviews go to Neon (memory `feedback_neon_default_reviewer.md`).

## State

| Unit | Where | State |
|---|---|---|
| X5 cell table | `audits/rc650_x5_cell_table.md` | **Neon r2 folded `65e1db400c`**. Record `rc650_x5_cell_table_review_neon_r2.md`: REJECT, 2 BLOCKER + 5 MAJOR, all lead-verified. **Round cap reached** (Terra r1 + Neon r2). The fold adds new mechanism that no reviewer has seen; these are named questions **Q-X5-1..5** at the end of the table, binding on the X5 diff review (complex tier). Tell the operator that the brief is built on a round-2 REJECT that was folded and lead-verified only |
| X5 anchors | `scripted_steps_20261212/rc650x5_anchors.txt` | 52 anchors, all matching (loop check, after the advisor corrections) |
| X5 brief + gate | not started | next |
| X2b | not started | as 13t |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X5 and X7 |

## 13x rulings (in the table)

- **K4 / K11:** nothing of the snapshot is deleted before DONE.
  - `StaleIDs` is set only as C2's last act, after every MAP put has succeeded. An F1 at step 8 leaves no stale set
    (D13). C4 resets the whole record.
  - K11 deletes `StaleIDs` in the DONE branch (`:1117`), **before** the publish at `:1118`, because the event's
    consumer reads the wiki rows.
  - Prod parity is INFERRED: `runner.py` reports upsert counts, but its write callees were not read.
- **Id determinism:** this was the advisor's point 5, and it is resolved. A row rewritten in place never changes
  visibility, because `markCompiledProductsHidden` (`:825`) hides every wiki row on every write and the other
  variants are always visible. Whether ids repeat still sizes residual (c) only.
- **K10:** a per-delivery slot `{leaseCtx, rec}` is created in the RUNNING branch **after** `claimTask` (`:727`) and
  deleted by a defer there, which runs before `releaseRun`. C2 fills `rec.NewIDs` **before** each write (partial Qdrant inserts are real,
  `qdrant/chunkstore.go:385-413`). New MAP keys are tracked by id (`id = state.Key`) via a per-key get.
- **C4 fence:** `slot.leaseCtx.Err() != nil` means no delete. It is not `LeaseLost`: a shutdown cancels without
  `errLeaseLost`. A missing slot also means no delete.
- **F4/F5** collapse into C3's single F1 discard. K6 shrinks: X5 no longer calls the reconcile; a shared
  `staleCompiledIDs` replaces it.

## Next

1. The X5 brief and `x5_gate.sh` (template `x4_gate.sh` + `x9_gate.sh`'s whole-package runs).
   - Packages, unit: `ingestion/task`, `ingestion/service`, `component/knowledge_compiler`, `engine` (inventory pin).
   - Integration (qdrant-go): `ingestion/task` only.
   - The brief carries Q-X5-1..5 and the P5.9 additions (D11, D12 panic hook, partial-insert fake).
   - The X5 diff review is complex tier.
2. Open table items for the brief:
   - the embedder for a fork dataset's `embd_id` (§2.14 #8);
   - whether compiled ids are deterministic (residual (c));
   - nav rows never emitted by the component (INFERRED).
3. X2b in parallel. Optional runtime checks of RC-720/RC-722 are still open.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged). `AGENTS.md` holds the operator's change and
  stays unstaged.
- Worktrees removable as in 13t: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x9`,
  `/home/jo/rf/ragflow_go-rc710`. `-rc650x3` waits.
- Neon r2 run: 333 s, 39 tool calls, 0 denials, tree unchanged. 7/7 findings valid. It made one compliant `search_web`
  query (generic Go context docs).
  - Unique finds: step 7 deletes snapshot rows before DONE (R2-2), the partial Qdrant insert, and A4's lease-lost leak.
  - The lead had pre-found three gaps before it ran: the panic inside C2, the stale C2 signature and D8. Neon found all
    three too.
  - One scope suggestion was rejected: "fall back to ctx" when no lease handle exists, which would silently remove
    the fence.
  - Setup: scratchpad `861201347769/neon_settings.json`, the brief and run command as in 13t.
- Lead lesson 13x: a rule like "never delete X" must be checked against every **delete inside the run**, not only the
  discard sites. The reconcile at step 7 was a delete the discard ruling never looked at.
- The lead's own first fold had three gaps, which the advisor caught before handoff:
  - F1 after step 7 still let K11 delete the snapshot;
  - the slot was created before the claim that protects it;
  - K11 ran after the publish.
  - Each was fixed by a lead correction (not a review round), and the anchors were re-checked: 52 of 52 match.
