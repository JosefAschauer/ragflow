# Lab handover 2026-12-04 (q) → next lab session

Supersedes `handover_20261204p_lab_next.md`. That handover's "Next (lab)" section still applies, and so do the
sections it carries forward. No runtime was touched.

## Done since (p): one prod relay, register only
- `743106780`: the RC-438 split. Prod `49bc3f72b` (invariant 305, not live) fixed `_struct_upsert_graph_json`
  (:2653) and `_struct_upsert_tree_graph_rows` (:2712), and changed `compiler.py` `_compile_tree_templates` so the
  tree rows are written in their own `try`. `_common.py:321` was left because nothing reaches it. RC-438 now has a
  production status for each row. New: **RC-440** (D: a compile with a missing graph JSON or partial tree rows still
  succeeds) and **RC-441** (D: the tree-row writer deletes before it inserts, with no rollback). Tally: D 96, all
  records 449.
- Lab twin check (in the RC-438 entry): both writers are reached only through the guarded paths of RC-435, so the
  class stays D and the fix arrives with the re-vendor. Go has no twin writer: the graph blob is gone, graph rows
  are pipeline chunk products whose insert errors are returned, and the merge writer inserts before it deletes.
- Prod was sent an acknowledgement. This change was not reviewed: it relays prod's facts in the register, and the
  Go citations were read in this session.

## Next (lab)
Unchanged: the cloud window waits on the operator's Q-B and Q-D (Q-E for Phase 8), the re-vendor waits on RC-417,
and the operator still has to decide the P-PARSERS text-layer unit, the RC-430/432 unit, the oracle user and the
migrator question. When prod relays the RC-439 fix commit, update that entry.

Foreign: the 4-line `AGENTS.md` change from another session, never staged.
