# Handover R54: first the upstream rc3 merge (D15), then P2b and the P2 merge (written 2026-11-03)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and MEMORY index (especially "Rebase history", "Rebase
verifier subagent", "Fresh upstream rebase", "Revert discipline", "Post-rebase deps", "rc2 build.sh wipes native
cache", "Go-lab enrichment/VG next"). Then this file. Read the Part 2 documents only when Part 1 is done.

## Order

1. **Part 1, D15: merge upstream `v1.0.0-rc3` and deploy it in the lab.** First, because the operator asked for
   it "asap" (2026-11-03) and the later live parse should run on the rc3 stack.
2. **Part 2, P2b: fix the captionless-image duplicate text, then merge and deploy P2 (RC-49).** Start only after
   the rc3 deploy is verified. P2's branch then merges onto the rc3 tip (no conflict expected: rc3 changes no file
   under `vision_sidecar/`, P2 changes only `vision_sidecar/` and docs).
3. Then the plan continues: P3 (A2 stub on a throwaway), P4 (cloud egress, operator OK, at most 10 paid calls), P5
   (TCM switch + re-parse, operator go), per `artifact_enrichment/tcm_grouping_plan.md`.

Register sweep at the end of every session (`docs/develop/production_bug_register.md`; `git diff` it before
staging, another session edits it live).

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, local, unpushed)

- Tip `ef2d67be7` (or later docs). rc2 (`ac29b4b29`) was merged as D14 (`58fc184ee`, 2026-10-23) and is the merge
  base with rc3.
- P1 (range failure carries the fork's message) deployed 2026-11-02: merge `86179fe2b`, ledger `58f2bdced`, binary
  `6c68d1a81e08…` in `build/bin/ragflow_server`, previous kept as `build/bin/ragflow_server.9f894.bak`.
- P2 (RC-49, every EPUB image its own image chunk) is reviewed but **not merged**: worktree
  `/home/jo/rf/ragflow_go-p2epub`, branch `lab/p2-epub-images`, commits `4dfd63590`, `590a34ed3`, `13638d1e6`.

---

## Part 1: D15, upstream v1.0.0-rc3

Template: `d14_rc2_merge_log.md` and `d14_rc2_invariant_verification.md` in this directory; invariants L1-L37 in
`docs/develop/go_lab_rebase_prompt.md`.

Facts (2026-11-03): `v1.0.0-rc3` = `03c124615` (2026-10-30, remote `origin`), 467 commits after rc2, 2,108 files
changed, **0** under `vision_sidecar/`. 115 files changed by both rc3 and us since rc2, mostly `internal/service`
(44), `web/src` (22), `internal/handler` (8), `internal/server` (6), `internal/dao` (6), `internal/agent` (5),
`internal/storage` (4), `internal/ingestion` (4).

1. Merge-over-replay into a fresh worktree `/home/jo/rf/ragflow_go-rc3` (never `isolation: worktree`);
   `codegraph init` it before briefing any agent. Mergiraf + rerere + zdiff3 are configured; hot files are pinned
   `merge=text`.
2. Resolve hunk by hunk with a per-hunk log `d15_rc3_merge_log.md`: fork/lab code is authoritative, upstream merges
   in; never blunt-checkout a side of a mixed file. Hunt silent auto-merge regressions the way D14 found three
   (upstream branches added before fork guards, outer locks, test bodies). Attribute inherited defects to upstream
   (upstream WIP younger than a week is not ours to fix).
3. Migrations: `--migrate` dry run on a lab DB copy (D14 caught a `DropTable` inside the L18 migrate lock this
   way); check dropped/renamed tables against the sidecar's `DROPPED_TABLES` and the step-0 answer boundary.
4. Verify: `rebase-invariant-verifier` subagent against L1-L37; `bash build.sh --test` (unit tier) on a separate
   `GO_LAB_BUILD` root for the rc3 pin set; LLD 20 and each mode's `--help`; sidecar host tests (named files only)
   and `python3 -B vision_sidecar/vendor_tool.py verify`; frontend `package.json` orphan check before any lockfile
   change; frontend lint/type-check.
5. Review: codex `TIER: complex` on the resolution, cap 2 rounds.
6. Lab deploy (shared state; get the operator's OK if the classifier blocks): no ingestion RUNNING, back up the
   binary and the DB, one `--migrate`, recreate api/ingestor/admin together; retrieval smoke on the three datasets
   (HTTP 200, 30 chunks); log scan `byte drift|traceback|panic`; step 0 re-run, unpaid scripted variant.
7. Record: ledger checkpoint, `project_rebase_history` memory, new invariants (L38+) in the rebase prompt.

---

## Part 2: P2b, captionless-image crowding, then the P2 merge

Read: in `artifact_enrichment/`, `tcm_grouping_plan.md`, `p2_rc49_design.md` (binding, with its r1/r2
amendments), `p2_mutation_log.md`, `review_p2_diff_r1.md`, `review_p2_diff_r2.md`,
`p2_rc49_reach/post_fix_table.txt`.

### P2 as it stands

Diff reviews r1 SHIP WITH FIXES, r2 SHIP (cap reached). Verified by the main session: lab-image vendored tests 142
passed (EPUB, base64, every `test_naive_*`); host `test_vendor`/`test_canonical`/`test_canonical_index_vision`
113 passed 14 skipped; pyright lab config 6 errors = baseline; `vendor_tool verify` true; the F1, R2-1, R2-3
mutants re-run and red. Reach: 6,269/6,269 images stored on the 29 lab books, max 12.24 MiB per range, max 2,036
objects (limit 2,048), max 8,511 chunks.

### The problem (operator 2026-11-03: "Fix crowding first")

A captionless image takes the nearest preceding prose section as its text (`naive.py` `_epub_chunks`). That
section is also in the preceding text chunk; both survive retrieval (different pseudo-pages) and nothing dedupes
content. Affected (column `prec` in the reach table): Potent Points 415, Acupressure (Unbekannt) 318, Mastering
Yang 296, Complete Book 147, Acupuncture Physical Medicine 79, Healing Your Eyes 70, Western Herbs 65, …

### Facts already pinned

- Collapse key (`vendor/rag/nlp/search.py:220-234` `_candidate_key`): with `prefer_regions=False` (chat;
  `dialog_service.py:1269`) an image chunk keys to `doc::page_num_int` like a text chunk; with
  `prefer_regions=True` a region-like payload (`img_id` + doc_type image/figure/table) keys to
  `doc::region::<img_id>`. Consumers: `search.py:383`, `:644`, `:798`.
- Embedding (`task_executor.py:2244-2253`, PB-3): a chunk whose embedding text is empty is still stored but is not
  encoded and has no text vectors.

### Facts to pin before the design (each picks between shapes)

1. Collapse survivor rule in the loops at `search.py:383/644/798`: on a shared key, best score, first seen, or
   merge? It decides whether shape B silently drops the rest of a merged text chunk.
2. Does an empty-text image chunk still reach region-vision encoding on a vision dataset
   (`_region_chunk_candidates`)? Is any EPUB in a text-only dataset? Lab `list.tsv`/`docs.tsv` plus a read-only
   prod SELECT of the EPUB documents' knowledgebase `parser_config` (vision on/off, `image_context_size`).
3. `image_context_size` on those datasets: with context on, an empty-text image still gets bounded neighbour text
   without copying its own section. That is a dataset-config lever, not code.

### Shapes for a one-page design `p2b_crowding_design.md`

One row each: duplicate text, text-only retrievability, collapse with `prefer_regions` True/False, fit with the
operator's "image chunks" decision.
- **A, captionless → empty text, context still applies.** Keeps every image its own chunk. Lead with it unless
  fact 2 shows a text-only EPUB dataset.
- **B, captionless image shares its donor text chunk's pseudo-page.** Dedupes in chat only; reverses the r1 "one
  ordinal per chunk" rule for that pair, which the design must justify; risk set by fact 1.
- **C, attach the captionless image to the preceding text chunk's `img_id`, no twin.** No duplication,
  text-retrievable everywhere; a scoped departure from "every image its own chunk"; only the first of a run
  attaches.

Then codex review `TIER: complex` (cap 2) → implementer in the same worktree (rebased or merged onto the rc3 tip
first) → diff review.

### Implementer brief must say

- `test_f3`, `test_f4`, `test_r2_1`, `test_r2_3` and the C6 fallback cases assert fallback text: replace them and
  supersede their mutation-log rows; R2-2 becomes moot under A or C.
- Cells: captionless image with and without context; captionless run; leading image; table-only book. One pin per
  cell, each mutant red.
- Reach acceptance: re-run `post_fix.py` on all 29 books; `prec` = 0 under A/C; report the no-text count.
- Manifest: `vendor_tool.record_lab_changes`, then write with `render_manifest` (sorted keys); update the L1 bullet
  in the rebase prompt; add a mutation-log section.
- Lab-image tests need a writable copy of `vision_sidecar` and `-v <scratch>/p2epub/conf:/lab-assets/conf:ro`
  (the minimal `service_conf.yaml`). Root-run containers leave files the copy's owner can't delete: use a fresh
  directory per run.

### Merge gate and after

- The operator decides on merging with recorded gaps: World Century's 2,035 inline glyphs (text chunks 552→2,224,
  2,036 region units on TCM vision); table-only books with empty-text images (Acupuncture PM 291 of 326); the
  2,036/2,048 object margin; F13 (no lab channel for a completed parse's message).
- Merge into the main checkout only with no ingestion RUNNING (bind mount).
- Live parse of Potent Points (419 images) on a throwaway dataset with vision on; smoke retrieval including a
  query at a formerly captionless-image paragraph; log scan incl. `images not stored`; delete the throwaway.
- Ledger entry (lab gaps: F13, object margin, Pillow 12.2.0 vs pinned `>=12.3.0`); RC-49 register entry gets the
  merge commit. Tell the prod-fix session the files the fork port touches (listed in RC-49 "Lab status") and
  answer its earlier re-vendor and RC-35 B question; note how prod's `progress_msg` shows the extra
  `callback(0.8, msg)`.

---

## Rules that bit before

- Never `pytest` the whole `vision_sidecar/` on the host; always `python3 -B`.
- `vision_sidecar` is live-mounted from the main checkout: no ingestion RUNNING before changing it there.
- localhost:6333 is production Qdrant; production (`/home/jo/rf/ragflow_p1`, its containers and data) is
  read-only.
- A pin must fail on its mutant. Review cap 2 rounds, then the operator decides.
