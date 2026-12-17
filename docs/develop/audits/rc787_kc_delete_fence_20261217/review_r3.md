# RC-787 plan review r3 (plan r2 @ 80c1f22bde): extra round authorized by the operator, narrow, the last one

The operator chose option (b) of review_r2 on 2026-12-17: fold N1-N8, then one narrow round 3 on the r2 deltas.

Reviewer: agy Neon (`gemini-4-neon-high`), with the same setup as r2.
- The run: 726 s, 0 denials, 0 `search_web`, tree unchanged.
- The brief (lab scratchpad `656086247657/neon_brief_r3.md`) asked Neon to *break* the r2 mechanisms (attacks
  A1-A6), not to confirm N1-N8.
- Raw review: `656086247657/neon_r3.md`.

Before the run, an advisor pass found three further r2 problems, which were fixed in `80c1f22bde`:
- `TouchRestoreLease` re-arms a lapsed lease and gives a false "lost" on a same-second touch;
- the dirty reads locked by `dataset_id` with no check of the index choice;
- a window where a claim statement that started before the lease reaches its row after the revoke.

Verdict (Neon): **SHIP WITH FIXES (text-level)**. The core survives A1-A5: the `delete:` lease,
`touchDatasetLease`, `Finish` before the row transaction, the primary-key revoke, the dirty-fence lease read, the
two-phase guard, and kc last.

## Findings. Lead check: all 9 valid; folded as plan §2.5

| ID | Sev | Finding | Lead check |
|---|---|---|---|
| R3-1 | High | `ErrDatasetChanged` lives in `package dataset` (`crud.go:33`), which imports `service` (`:22`), so U1 and U3 cannot use it; the keeper refusals would return 500 | true; one `knowledge_compile.ErrDatasetLeaseLost` |
| R3-2 | High | `BumpPurgeTokenUnderFence` (`crud.go:631`), `deleteDatasetEngineData` (`:666`) and the folder query (`:699`) run on the raw `ctx` | true |
| R3-3 | High | keeper: no per-touch timeout and no independent deadline; a hung touch outlives the margin | INFERRED, sound; timer + `tickCtx` + 30 s bound |
| R3-4 | High | `DELETE wiki_document_dirty WHERE dataset_id=?` can take a full scan and lock other datasets | sound; delete by the locked primary keys; late orphans self-clean (`knowledge_compiler_wiring.go:223-227`) |
| R3-5 | Med | retrying phase 2 alone repeats the duplicate-key S → X pattern | sound; retry phases 1 and 2 together |
| R3-6 | Med | "first consistent read" was false: `crud.go:732` and `:741` read earlier | true; wording; correctness rests on the fence and the expiry check |
| R3-7 | Med | the task fixtures (`knowledge_compiler_wiki_reconcile_test.go:137`, `rc650_x6_test.go:367`) lack the kc table | true |
| R3-8 | Low | `BeginDeleteLease` can leave an idle orphan kc row after a failed second delete | accepted residual R12 |
| R3-9 | Low | `Release` before `Finish`; sorted ids; batched primary-key deletes; the cause test via `errors.Is`; a line ref | folded |

## Remaining risk (after the fold)

- **Unproven until the integration tier:**
  - every MySQL lock and index behaviour on populated tables;
  - R3-3 (the keeper under lock waits) and R3-5 (concurrent first publishes).
  - These go to the U1 MySQL pins and the U2/U3 Astra pass.
- **Accepted, bounded:**
  - primary-key gap locks when a locked id vanished concurrently;
  - a transient retryable refusal when a refused stale dirty claim has not yet reset its row.
- **Pre-existing:**
  - residuals R1-R10;
  - the user route's range deletes (`user_delete.go:1186`, `:1234`);
  - cross-host clock skew on the `DATETIME` lease comparison (single host in the lab).
- **New residuals:**
  - R11: late pending dirty rows, which clean themselves up;
  - R12: an idle orphan kc row.
