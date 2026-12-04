# Lab handover 2026-12-04 (n) → next lab session

Supersedes `handover_20261204m_lab_next.md`. Its "Optional cleanup" and "Next (lab)" sections still apply unchanged,
and so do the "Runtime" and "Open (carried)" sections of (l). No runtime was touched in this session: binary sha256
`b393a362…`, live conf md5 `e94f2487`. The api, ingestor and admin containers were created at 17:13Z, which is the
T3a deploy's second recreate (`deploy_t3a/README.md`), not a later event.

## Done since (m): register entries relayed by the prod session
- `1814af1a7`:
  - RC-433 (C): the visual-graph collection probe swallowed errors. Prod fixed it in `b3508c03b` (not live). The lab
    reaches it through `fork-vg.v1`, but has no legacy collection in qdrant-go. Trigger: the next re-vendor of
    `visual_graph.py`.
  - RC-434 (D): prod's gate honours `PYTEST_ADDOPTS`. The script is not vendored, and `forktest.sh` passes only named
    variables into its container.
- `28d7d9d66`, all from prod's invariant 303 unit (`78280760c`, not live):
  - RC-435 (D): structure-merge store writes.
  - RC-436 (C): `QdrantConnection.insert` returns a stale error after a successful retry. It reaches lab index mode
    as a false failure that the Go compensation cleans up. Trigger: the qdrant_conn re-vendor.
  - RC-437 (C): two order-dependent prod tests.
  - RC-438 (D): the grouped knowledge-compile record rows.
  - D reach (RC-435, RC-438): the plan refuses `structure_compile` (`canonical_plan.py:416-418`), and no canonical
    mode calls `TaskHandler.handle` or `_run_dataflow`.
- Not done: an independent review of these classifications. They are reach reads, written into the entries with
  file:line evidence.

## Re-vendor pass (when prod's RC-417 fix lands)
Besides RC-410 A and RC-389, the pass now also carries `b3508c03b` (RC-433) and `78280760c` (RC-436, plus the
structure.py invariant 303 change, which has no lab reach) with their pins.

## Next (lab)
Unchanged from (m): the cloud window waits on the operator's Q-B/Q-D (Q-E for Phase 8). The re-vendor waits on
RC-417. The operator decides the P-PARSERS text-layer unit, the RC-430/432 unit, the oracle user and the migrator
question.

Foreign: the 4-line `AGENTS.md` modification from another session, never staged.
