# Handover S2g: R1 landed; next W2c (written 2026-10-23)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and MEMORY index (especially "Go-lab R1 deployed", "Go-lab D14
rc2 merged", "rc2 build.sh wipes native cache"). Then this file. Then `w0_design_v3.md` §2.5 (S26), §2.6 (S27) and
the §9 rows S26/S32/S33/S35, and `w2b_design.md` §2 "Not in W2b".

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, all local, unpushed)

- **R1 merged and deployed:** `21c7df945` (ledger `a7fe873f8`). Query worker carries `rerank_fallback` on every
  result frame; Go WARNING + `/retrieval` marker; live cell PASS (ledger checkpoint 2026-10-23 "later").
- **Binary:** `/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server` is the R1 build (built in the `build-rc2` root;
  previous copy `backups/ragflow_server.20261023_pre_r1`). api and admin run it; the ingestor still binds the
  pre-R1 inode until its next restart (compatible: R1 changed only the api's fork query route).
- **Deploy rules learned:** restart admin after every api restart (admin shares the api's network namespace);
  the query pool keeps workers, so a sidecar change reaches query mode only after an api restart; rollback of a
  wire change goes in the reverse order of its rollout; `rtk proxy docker logs` (RTK summarizes `docker logs`).
- **Worktree lab-runtime tests:** mount the worktree's `vision_sidecar` read-only at `/sidecar` with the ingestor's
  other mounts listed explicitly (`--volumes-from` cannot override `/sidecar`). The 19 `test_q1e_window`
  ProbesScript/ProdRoGuard failures are sandbox-environmental (identical on main with the README command).
- Build roots: keep using `build-rc2` (shared root's `build/cpp` not rebuilt for rc2).

## Next steps, in order

1. **W2c**: Go gateway shapes S26 (doc-metadata retrieve) and S27 (doc-metadata search) in `internal/forkquery`
   (`shapes.go`, `gateway.go`; `gateway_test.go:651`'s doc-meta refusal stays for every other request):
   impact analysis → audit (enumeration of shapes/readers) → review → implement → review (cap 2).
2. End S2 with `handover_s3_go_chat_stream.md`.

Fable is allowed for W2c coding and planning (operator, 2026-10-23; credits available). Run the planner and
implementer agents with `model: "fable"` (the `implementer` agent works in its own `/home/jo/rf/ragflow_go-<topic>`
worktree; run `codegraph init` first). Reviews stay on the codex-code-reviewer tiers.

## Production is moving: re-vendor workstream (found 2026-10-23, not started)

- The lab's vendor base is fork `d0cfeec38` (`vision_sidecar/manifest.json` `source_head`). The fork has since
  added 31 commits, with invariants 172-192, and they change 85 vendored files. Most are this register's own entries
  (PB-*, RC-*) fixed in production. The lab already carries its own fixes for many of them as L1-recorded vendored
  edits, so a re-vendor reconciles the two fixes for each file. It is not a copy. Taken by neither side yet: RC-1
  and RC-2 (fork `462a10720`), and the inv-188 follow-ups (register lines "Not taken into the lab" and "lab
  re-vendor pending").
- A production session was mid-change on 2026-10-23, with these changes uncommitted: invariant 193, vector-less
  bookkeeping rows (`VECTORLESS_BOOKKEEPING_KINDS` in `rag/utils/qdrant_conn.py`, `available_int: 0` in
  `dataset_structure_merger.py`). This is the register's RC-5/RC-6 class. Do not re-vendor a moving target. Wait
  until that round is committed and deployed. Then update the register's "Production status" lines and plan the
  re-vendor as its own workstream: enumerate the files, review, then re-vendor through `vendor_tool.py` (L1).
- W2c touches only Go (`internal/forkquery`). It does not depend on the re-vendor and can run first.

## Open items

- R1 recorded gap: no worker-side pin for an `error`/`boundary` frame carrying records (`w2b_design.md` §12 item 3).
- D14 open items unchanged (`handover_s2f_r1.md` "Open items from D14").
- Removable merged worktrees: `/home/jo/rf/ragflow_go-r1` plus the list in `handover_s2f_r1.md`.
