# Handover 2026-12-11d (lab session): RC-644 enumerated, waiting on the operator

This handover supersedes 11c. Everything in 10l's "Carried (binding)" section and 10t's open caveats still holds.
The next free register number is **RC-650**.

## State

- **Main checkout:** branch `spike/go-qdrant-rc1`. The tip is this file's commit, after `5b24199b9c` and
  `df1e6c0af2`.
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`, unchanged.
  - `AGENTS.md` belongs to the operator; leave it unstaged.
- **Lab app:** unchanged since 11b (binary `b781929f…`, web `dist-f9fbdd678`).
- **Leftovers from 11b, still deletable:** the worktree `/home/jo/rf/ragflow_go-u9`, and `build-wp17/u9-work` and
  `u9fix-work`.

## Done this session

- **RC-644 enumeration:** `audits/rc644_enumeration_20261211.md`.
  - Explorer sweep: `audits/rc644_sweep_explorer_20261211.md`.
  - Sol r1 came back REVISE, F1-F13. All are folded. `audits/rc644_review_sol_r1.md` holds the reviewer's final
    report only; the full transcript was not kept. Round 2 was not run (§8 gives the reason and the residual risk).
- **Findings:**
  - The G2 ghost-cleanup guard also fails wiki-only batches that retract a deleted or disabled compiled document,
    and the batch retries without end. This is lead-read; the runtime check found no evidence either way.
  - A fix serves only the upstream `ChunkStore`. Fork-profile datasets, which are prod-shaped, stay refused by the
    bounded engine, for wiki too.
  - The structure keyword fallback (`structure_graph.go:1309-1318`) is refused by the store's fixed lexical field set.
  - Prod runs `DOC_ENGINE=qdrant` with no structure gate. Parity is at engine level only.
  - The trigger is re-queried at every nesting level: 0 bindings.
- **New register entries:**
  - **RC-648 (C):** the `kg_build_meta` marker outlives its last entity. It is engine-independent, and prod Go has
    the same early return.
  - **RC-649 (C):** a deterministically failing compile batch retries without end, and `error_msg` is cleared at
    each claim.
  - Neither was sent to the prod session. The protocol has no lab-to-prod relay rule; mention them if prod asks.

## Next, in order

1. **Operator decisions.** Ask them verbatim:
   - "RC-644: issue a work order for shape (a), serving dataset structure on the upstream Qdrant ChunkStore with
     pins P0-P15 (enumeration §7), RC-648 riding as B? Or keep it at C?"
   - "Is wiki compilation on Qdrant a go-live requirement? If yes, RC-644's G2 path becomes an A-candidate."
2. **If (a) is ordered:** write the fix-unit design first. It must settle:
   - O13: the default field set versus another option; read prod's Qdrant keyword fallback first;
   - the SUSPECTED cells: F8 (does dataset create carry a Compiler template id?), F10 (the fork-profile refusal under
     (a)) and F12 (uppercase operators);
   - the not-lead-read r1 cells: F5 in part, F6.

   Review the design with the pin table, then build it in its own worktree (`ragflow_go-<topic>`, plus
   `codegraph init`). Acceptance is U8's runtime compile plus the P0 runtime scenario, which also re-checks RC-645.
3. **Other operator items:** the corner gold set (C4 in 10l) and the E24 write-path design.
4. **10l's "Unrelated findings to schedule":** each as its own small unit.
5. **Register:** RC-639, RC-640, RC-644, RC-645, RC-646, RC-648 and RC-649 are C, with no fix unit. RC-647 is D.
