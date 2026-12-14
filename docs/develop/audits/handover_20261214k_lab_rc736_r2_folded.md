# Handover 2026-12-14k (lab session): RC-736 design closed (Neon r2 folded, round cap); implementation next

This replaces 14j. Ledger 14k has the facts. Next free register number: **RC-739**, reserved for the U1 keyword
interim; register it when U1 lands, together with the three register candidates at the end of `rc736_design.md`.
The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Unit | State | Next |
|---|---|---|
| RC-736 design (`audits/rc736_design.md`) | Closed. Sol r1 and Neon r2 (`audits/rc736_design_review_neon_r2.md`, SHIP WITH CHANGES, R2-1 to R2-7 lead-verified and folded) in `c0cde906d2` and `b846ccd29c`. The round cap is reached; the page's "Review record and remaining risk" section lists what is unreviewed | — |
| RC-736 class | **A** (register entry updated). U2 step 0 is done: `audits/rc736_step0_20261214.md` | — |
| RC-736 implementation | Worktree `/home/jo/rf/ragflow_go-rc736` (branch `rc736/reads`) is created and codegraph-indexed, but it is still at `b303bbceea` | See the steps below |
| RC-738, RC-737, RC-732/734, X10, X8 follow-up | Unchanged from 14i | — |

## Next steps, in order

1. Fast-forward the worktree to the design head: `docs/develop/audits/scripted_steps_20261212/wt_setup.sh
   /home/jo/rf/ragflow_go-rc736 b846ccd29c`.
2. **U2 brief preconditions** (`rc736_design.md` U2 step 4). The bucket guard in `GetDocumentImageForDocument`
   applies to upstream datasets too. Before the U2 brief, do the three checks:
   - an `explorer` enumeration of every `img_id` writer (Go and sidecar);
   - a qdrant-go count of points whose `img_id` prefix is not the payload `kb_id`, over the fork text, vision and
     upstream `chunks_ragflow_*` collections;
   - a read of the image fixtures in `preview_image_test.go` and `document_test.go`.
   If any of them finds a mismatch, narrow the guard to fork datasets in the design.

   U1 and U3 do not depend on these checks.
3. Check the collation of `fork_dataset_profile.kb_id` on lab MySQL (via the golab secret). If it is binary, the
   letter-case pin row (R2-6) cannot be built as written: rewrite that pin row before the brief.
4. Write the gate `scripted_steps_20261212/rc736_gate.sh`, based on `x8_gate.sh`: the unit tier, plus the mysql runner
   joined to qdrant-go for the engine pins, the collation pin and the handler-level DONE test.
   - Run-unique tenant `u7it<run>` with the sweep trap; the U2 pins seed the legacy tenant-wide vision collection.
   - `ALLOW` covers: `internal/engine/{fork_reads.go,fork_qdrant_router.go}`, `internal/engine/types/*`,
     `internal/engine/qdrant/docengine.go` (plus any new file there), `internal/dao` (the moved generation
     functions), `internal/ingestion/forkrun/purge.go`, `internal/service/chunk/chunk.go`,
     `internal/service/document/document_artifact.go`, `internal/handler/{chunk.go,dataset.go}`, and the new
     test files.
   - `CELLS` and `MUT_CELLS` come from the design's pin table: one cell per row, one mutant per clause.
5. Then the brief, and one Sonnet implementer in the worktree: U1, then U2, then U3, each its own commit. Diff
   review: Terra or Sol for r1, Neon for r2.
   - The diff-review brief names the bucket guard and the legacy generation query as explicit questions. The guard
     makes the review TIER complex.

## Notes

- DONE for U1 needs a handler-level integration test on the real router and qdrant-go, or an operator click.
  Otherwise it is UNVERIFIED. Reading a lab API token is still denied.
- Neon r2 setup that worked (0 denials): settings `/tmp/claude-1000/s/196742482336/scratchpad/neon_settings.json`
  (`read_file` rules for ragflow_go, ragflow_p1 and the scratchpad), `--add-dir` scratchpad and ragflow_p1, and
  `--output-format stream-json`. The review text is `.result.response` of the last line.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- `qdrant-go` is at `172.20.0.2:6333` (container IP only).
- The merged worktrees listed in 14h can still be removed.
