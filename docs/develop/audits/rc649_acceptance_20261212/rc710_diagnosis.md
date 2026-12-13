# RC-710 diagnosis (2026-12-13, lab session 13f)

**Verdict:**
- **Cause:** one knowledge-compile batch reads a document's status twice, and the stored Wiki contribution does not
  follow the second read.
- **The defect predates U5.** It needs upstream's page-load status filter (#20154) together with the contribution
  store.
- **U5 widens it.** In the S-1 shape, U5's status read removes the batch that used to heal it.
- **Class:** lab **A** (unchanged).
- **Prod:** no twin observed (see Consequences).

## Mechanism (code, `HEAD` ba504d986c)

1. **First read: classification.** `processBatch` reads `document.status` once for status winners
   (`documentStatuses`, `consumer.go`, RC-653 U5). Status 1 classifies d as completed.
2. **The contribution is built without a status filter.** `prepareWikiContributionDiff` builds d's current
   contribution from `LoadDocProductsByDocs` (`wiki_contribution.go:341`, `reader.go:282`). The diff against the
   stored (empty) contribution yields the affected slugs.
3. **Second read: the page load.** The load reads status again: `LoadDocumentWikiPagesBySlugs` → `enabledDocumentIDs`
   (`reader.go:455`, `doc_id IN` the documents not at status 0; upstream #20154). If a disable committed after step 1,
   d's pages are dropped, and the merged pages are written without d.
4. **The batch stores the contribution anyway.** `commitWikiContributions` stores d's contribution from step 2 (the
   end of `processBatch`), whatever step 3 loaded.
5. **Every later enable is a no-op.** Any later batch that classifies d as completed finds previous == current: no
   affected keys, no page load, no write. d stays missing from the merged pages while it is enabled. Only a batch
   classified as disabled deletes the stored contribution, and only then does the next enable rebuild the pages.
   (Holds while no other document's batch affects the key; Terra r1 #9.)

**A third status read (the graph):**
- `ProjectWikiGraph` builds the graph from `loadActiveDocumentWikiPages` (`writer.go:1881`). That function calls
  `enabledDocumentIDs` again, at projection time, over the document-level pages.
- `enabledDocumentIDs` has exactly these two callers (`codegraph callers`). The other is
  `LoadDocumentWikiPagesBySlugs`.
- Every batch that reaches the merge re-projects the graph (the early exits at `:897`/`:977` do not; RC-712). So S-1's later 0/0 batches (25.538, 26.059: 3 pages
  projected, 3 entity and 4 relation rows) projected d2 at status 1, while the merged pages stayed without it.
- That explains the observation "entities and relations list d2, pages do not". The graph follows the current status
  on every batch. The merged pages and the contribution do not.

**Mirror direction (seen in the event-rule cell):**
- A batch classified as disabled strips d and deletes its contribution.
- If an enable commits before its page load, the load re-adds d's page.
- The merged pages then carry d, but no contribution does. The next enable heals this (previous empty → affected).

## Evidence

- **A6 S-1 log** (`res/a6/ingestor_log.txt` lines 139-187). The first `[E]`:
  - 24.291 classified completed.
  - 24.503 "3 affected page(s)".
  - Page load between 24.510 (`loading_products`) and 24.614. The D was published at 24.528, after its status
    commit. The ordering is consistent with the cause but not proven by timestamps; the product count is the
    evidence.
  - 9 products loaded, not 12 (3 slugs × 4 enabled documents; d2 missing). 3 rows written, contribution committed.
  - `[D,E,D]` at 25.126 classified completed, then 0/0. The final `[E]` at 25.652 gave 0/0.
- **Deterministic matrix:** `TestRC710Diag`, branch `rc710/diag` commit `0ce94ca077`, worktree
  `/home/jo/rf/ragflow_go-rc710`; output in `res/rc710/diag_run1.txt`.
  - **Harness:** the U5 unit harness (sqlite document table, fake reader, real consumer). The fake slug load applies
    the production `enabledDocumentIDs` result as a `doc_id` filter. That models the engine query, not runs it.
  - **The status flip:** a hook commits it between classification and page load.
  - **The event rule (base):** the consumer runs without a DB handle. All 75 lines U5 added to `consumer.go`
    (2edfe68419, +75/-0) sit behind `c.db != nil` / `statuses != nil`, so this is the pre-U5 rule.
  - Each cell starts with d disabled, unmerged and without a stored contribution.

| Cell | Batches (d status at start; flip before page load) | Stored contribution and merged pages disagree after batch | End: merged page carries d |
| --- | --- | --- | --- |
| control, status rule | `[E]`@1 | none | yes (PASS) |
| control, event rule | `[E]`@1 | none | yes (PASS) |
| S-1, status rule (U5) | `[E]`@1→0, `[D,E,D]`@1, `[E]`@1 | 1, 2, 3 | **no** |
| S-1, event rule (base) | same | 1, 2 (mirror) | yes (healed by batch 3) |
| split, status rule (U5) | `[E]`@1→0, `[D,E]`@1 | 1, 2 | **no** |
| split, event rule (base) | same | 1, 2 | **no** |

**Reading the matrix:**
- Batch 1's divergence is the same under both rules.
- The split shape ends wrong at base too, so the defect is **pre-existing**.
- Both ingredients are in U5's parent:
  - `git merge-base --is-ancestor 6fec6bba59 2edfe68419^` → true (#20154, the load filter).
  - The same check on `a3df588951` → true (it added `wiki_contribution.go`).
- U5 changes only S-1's end state: its status read classifies `[D,E,D]` as completed (status 1) instead of retracting
  it.

## Not done, and why

- **No lab rerun of S-1.** The race is timing-dependent, and a miss proves nothing. The A6 log timeline and the
  deterministic matrix carry the diagnosis. The lab end state was restored by A6's later steps, so the defect is not
  standing there now.
- **No mutation run.** The cells are diagnosis cells, not fix pins. Their invariant becomes the fix's pins, and the
  mutants run there.

## Consequences

- **RC-649 A6 cannot close on S-1 until RC-710 is fixed.** A6b proves U5's status read. S-1 fails on a pre-existing
  defect that U5 widens for that shape.
- **RC-709 is related.** A stored contribution that disagrees with the merged-page sources turns later enables into
  no-ops. Linked; not widened here.
- **Fix direction (for the fix unit's design, not decided here).**
  - The batch should make one status decision. Either the page load uses the batch's own classification (completed
    documents in, retracted documents out, other documents by the DB filter), or the stored contribution follows the
    pages actually loaded.
  - The design must cover both directions: the primary one (contribution without pages) and the mirror (pages without
    contribution).
  - It must also decide whether the graph projection (the third read) follows the batch's decision. Today it follows
    the live status.
- **Prod twin: none observed.**
  - Prod's Go copy of `reader.go` (last changed `a3df588951`, 2026-08-20) has no `enabledDocumentIDs` and no status
    read. Its `wiki_contribution.go` exists.
  - Prod's Python has no `wiki_contribution` or `contribution_state` match (`--include=*.py`, `.worktrees` excluded).
  - That `ragflow_test` runs the Python server rather than this Go ingestor is inferred from its entrypoint; not
    traced.
- **Review status:** the record and `TestRC710Diag` are not reviewed. The fix design's Terra r1 brief should include
  both, plus the reader list above.
