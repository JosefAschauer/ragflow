# Handover 2026-12-14t (lab session): R713 + R714 pins built; Terra diff r1 fix round next

This replaces 14s. Next free register number: **RC-745**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged. R713/R714 are pins only, so no deploy | — |
| Design | `audits/rc650_r713_r714_cells_20261214.md` (Terra r1 F1-F6 folded), brief `rc650_r713_r714_implementer_brief.md`, gate `scripted_steps_20261212/r713_gate.sh`. Committed `3e467b28d0` on `spike/go-qdrant-rc1` | — |
| Pins | `d992c0bd7c` on branch `rc650/r713` (worktree `/home/jo/rf/ragflow_go-r713`, base `359d621123`). 4 test files. Every cell PASS. 7/7 mutants KILLED (evidence `/home/jo/rf/ragflow-go-lab/build-wp17/rc650r713-evidence/`). No cell was red on HEAD, so no `EMPTY-BATCH-FAILS` | Fix round, below |
| Terra diff r1 | SHIP WITH CHANGES (gpt-6.1-terra, high). Session scratch: `/tmp/claude-1000/s/910508281082/scratchpad/terra_r713_diff_r1.md` | F1 + F2 |
| Open A | none after RC-650 closes | — |
| Open B | RC-68 (P-SYNC); RC-383 and RC-411 (P-PARSERS); RC-649 U7, RC-652 and RC-654's second half (blocked on operator OQ11); RC-653's residual | After this unit |
| X8 follow-up | The stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |

### Terra diff r1 findings (lead-verified only at the evidence level; re-check each at the cited line)

1. **F1, CHANGE.** The decoy checks compare only the payloads of known ids:
   - `tenantRows` at `task/rc650_r713_qdrant_integration_test.go:64-66`, which reads `x6q-s1..3`;
   - the single decoy id at `knowledge_compile/rc650_r714_qdrant_integration_test.go:158`.

   The cell table promises that every tenant-collection row stays byte-equal. Fix: a full scroll of `ragflow_<tenant>`
   with vectors (`with_vector`), plus the point count, compared before and after. Test helpers only.
2. **F2, CHANGE.** `knowledge_compile/rc650_r713_test.go:28` opens a shared-cache sqlite database named after `t.Name()`
   and never closes it. U2 leaves its row behind, so `-count=2` would hit a UNIQUE error on `:38`. Fix: `db.DB()` plus
   `t.Cleanup(Close)`, as `x6qSetupWith` does.
3. **F3, NIT (optional).** The `claim_is_not_acknowledged` subtest of R714K accepts any claim error. Either assert the
   recorded refusal, or drop the subtest (the `processBatch` subtest pins the refusal).
4. Reviewer caveat on `kq-onstore-false`: it was widened to route the view's `Search` too, which is sound. S1/S4 die in
   the `hasRows` read, not the consumer. This is recorded and needs no action.

## Next steps, in order

1. `daily_budget.py`.
2. Fix round on `rc650/r713`. A Sonnet implementer or the lead fixes F1 and F2 (F3 optional), in the test files only.
   Then:
   ```
   G="bash /home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/r713_gate.sh"
   $G go; $G unit; $G qdrant tq; $G qdrant kq
   ```
   Commit, then `$G mutants`, which must still be 7/7. Never edit the gate while it runs: bash reads it incrementally.
3. Round 2 is a Neon review of the fix diff only (12-12 rule: round 2 goes to Neon). Cap: two rounds.
4. Merge `rc650/r713` into `spike/go-qdrant-rc1` (fast-forward is not possible: main has the docs commit, so merge
   normally). No deploy is needed. Remove the worktree afterwards.
5. Live smoke (cell table §4.3), on the lab with the binary unchanged:
   - Switch one chunk of an **unbound** fork document off, then on again, through the API.
   - Watch the `wiki_document_dirty` row appear and be gone within one debounce (20 s) plus a run.
   - Check that the dataset's `knowledge_compile_docs` row is not `failed`.
   - Read the ingestor log raw (`rtk proxy docker logs …`): no `compile failed` line for the document.
   - Bound every wait.
6. Register: RC-713, RC-714 → DONE, RC-650 → DONE. Cite the pins and the smoke. Then add a ledger checkpoint and
   hand off.

## Notes

- The worktree has untracked `.codegraph/` and `.serena/` (Serena started during the Codex run). Never stage them.
- `.serena/project.yml` md5 in the main checkout is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md`
  change stays unstaged.
- In this runner the MySQL-tier tests skip: 2 in `task`, 13 in `knowledge_compile`, the existing ones.
