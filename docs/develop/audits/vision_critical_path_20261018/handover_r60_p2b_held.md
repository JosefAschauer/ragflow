# Handover R60: P2b implemented and reviewed, merge held (written 2026-11-04)

State: P2 (RC-49 EPUB images) and P2b (captionless-image crowding) are complete on branch `lab/p2-epub-images`
(worktree `/home/jo/rf/ragflow_go-p2epub`, local, unpushed). Main has been merged in, so the branch sits on the rc3 tip.
**The operator held the merge on 2026-11-04.** Nothing is merged into main, built, or deployed.

## Commits on the branch, after P2's `13638d1e6`
- `5d42af6a5`: design r4, `p2b_facts.md`, design reviews r1-r3.
- `44bd5ea15`: main (`b2d33d53a`, D15 rc3) merged in. Clean; only `go_lab_rebase_prompt.md` auto-merged.
- `ca87c3f50`, `7055cd01c`: implementation.
- `ecaf33a4a`: diff review r1 fixes (F1, F2).
- `a3755d77e`: diff reviews filed.
- `09d46fe14`: CANONICAL.md fix from diff review r2.

All docs are in `artifact_enrichment/`: `p2b_crowding_design.md` (r4, binding), `p2b_facts.md`,
`review_p2b_design_r{1,2,3}.md`, `review_p2b_diff_r{1,2}.md`, and the mutation log, section "P2b".

## What P2b does (operator decisions 2026-11-03/04)
- **Shape A, only where vision indexes.** A captionless EPUB image gets empty text only when the effective
  `vision_adaptive_scope` gate is on. Otherwise it keeps the old fallback text.
  - In prod, only TCM has the flag. Psychology, History and TCM Test don't.
  - One gate helper `vision_sidecar_required` serves all three sites.
  - The derived key `epub_vision_indexes` is attached to the `merge_ocr` copy at both merge sites.
- **Count and report skipped region images** (`id2image` returns None).
  - Fork: a progress message and a WARNING (at most 20 ids), and the count prefixes the failure texts.
  - Lab: a new index-result field `vision_region_skips`, with the presence rule "vision admitted and
    chunk_count > 0". Go has it in its exact field list and puts `regionSkipReport` in the index Step text.
  - One shared golden: `testdata/go_vision_index_result.json`.

## Evidence
- **Reach re-run on 29 books:**
  - TCM: `prec` 1,353 → 0; `empty` 335 → 1,688.
  - Psychology unchanged: 44 / 2.
  - All other columns are identical.
- **Main session, after the last commit:** `vendor_tool verify` true; no ignored files under `vision_sidecar`.
- **Implementer:**
  - vendored `test_task_executor` + `test_epub_images`: 137 passed;
  - lab `test_canonical_index_vision`: 72 OK; `_toc`: 35 OK; `test_canonical`: 49 OK;
  - host named-file pytest: 229 passed, plus 1 failure that also fails on HEAD (`test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes`);
  - pyright: 6 errors, the baseline;
  - Go `visioncanonical` and `forkrun`: ok.
- **Mutants:** every §4 cell has a pin, and its mutant goes red. Reviewers re-ran 6 of them.
- **Not done:** `build.sh --go` and the binary help, a live parse, any deploy.

## When the operator releases the merge (R54 "Merge gate and after")
1. The operator decides whether to merge with these recorded gaps:
   - World Century's 2,035 inline glyphs;
   - table-only books with empty-text images (Acupuncture PM: 291 of 326);
   - the 2,036/2,048 object margin;
   - F13;
   - Psychology, History and TCM Test keep the old crowding until their flag is set and they are re-parsed;
   - on TCM, a text hit on the donor prose no longer brings the figure; there is no locator prose for a vision-cited
     captionless image.
2. Merge into main only when no ingestion is RUNNING (bind mount). Then run `build.sh --go`, run the binary's help for
   each changed mode, and deploy.
3. Live-parse Potent Points on a throwaway dataset with `vision_adaptive_scope` on. Then:
   - smoke retrievals, including a formerly captionless-image paragraph;
   - a log scan for `byte drift|traceback|panic|images not stored|region images skipped`;
   - delete the throwaway.
4. Write the ledger entry and put the merge commit in the RC-49 register entry. Tell the prod session which files the
   fork port touches. The register candidates below go into `production_bug_register.md`.

## Register candidates (pre-existing, not yet entered)
- On a missing object, the lab fails the range (`SideEffectDenied`); the fork skips the image.
- Purge after a vision failure is best-effort.
- `id2image` writes one traceback per decode failure into the lab's 64 KiB stderr budget.
- Go runs never write `progress_msg`.
- Cancelling during the vision step reports "Vision indexing failed: Task has been canceled." under the original
  exception's code.

## Open operator questions (design §6)
1. Track a follow-up for adjacency between figures and nearby text (a visual-graph neighbour or pseudo-page)?
2. Set the flag and re-parse Psychology?
3. Use `image_context_size` as a dataset lever? It also affects PDF figures.

## Fable budget (operator 2026-11-03)
For planning complex work, use Fable at most 1/7 of the weekly budget per day, shared with the prod session. The week
resets Saturday 04:00 UTC. Fable runs in this slice: the design (11-03, ~160k tokens), r2 (11-03, ~228k) and
r3 (11-04, ~274k). The operator reported 17 % used on 11-03 evening; there has been no reading since.
