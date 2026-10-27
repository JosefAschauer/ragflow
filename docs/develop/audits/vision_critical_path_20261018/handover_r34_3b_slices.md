# Handover: r34 3b slices, then W6 f3 rf-chat-go (written 2026-10-27)

## Hard facts (verified 2026-10-27)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; r34 closed at `a2a9a9e82`; nothing pushed.
  Vendor tree at fork `88c02dfb0`. Services recreated 10:50:16 UTC; smoke 4/4, log scan 0, 13 TCM stub turns PASS
  (`revendor_r34_step3a/datastep/tcm13/`).
- Lab data applied (D22, `decisions.md`; `revendor_r34_step3a.md` §12.1): inv-200 indexes 12/12 (lab index set =
  production's, so the labdata importer schema check passes again), RC-28 page-size backfill 19,101 (rollback log
  `datastep/backfill_apply.jsonl.gz`), PB-3 5 points (backup `datastep/pb3_vectors_backup.jsonl`), heading-prefix
  reconcile nothing to do.
- No patch grounding on TCM turns is by design (vision top-K are regions; `search.py` `_ground_page_candidates`).
- Harness caps 300 calls / 450 attempts (D20) in both `s3b/record_answer_shapes.py` and the committed harness.
- D21: the lab acceptance renderer for A5/A6 is a NEW instance `rf-chat-go`. Production's `rf-chat` is never
  repointed or restarted. f3b (lab web citations) is deferred, not dropped. The Go API lacks
  `POST /api/v1/chats/:chat_id/completions` (`internal/router/router.go:322-348`).
- **New since r34 (other session, `7e8f513a3`):** fork invariant 208 (one coordinate frame for every crop) is
  committed in the fork at `8bf3c9621`, not deployed. Its register entry (RC-28) lists a lab re-vendor: `vision_frame.py`,
  `page_orientation.py`, `pdf_render_isolated.py`, `landscape.py`, `task_executor.py`, `artifact_enrichment.py`,
  `vision_pipeline.py`, `dialog_service.py`, `search.py`, `vision_rag.py`, `validation_utils.py`, SDK
  `DataSet.ParserConfig`, the dataset form (incl. `parser-config-utils.ts`), four `test_vision_frame_*_inv208.py`
  pins. Its data backfills B1/B2 need their own design and operator OK.
- The other session keeps uncommitted lines in `docs/develop/production_bug_register.md`: `git diff` before staging,
  stage only your hunks (`git hash-object -w --stdin` + `git update-index --cacheinfo`).
- Two old TCM Qdrant snapshots (2026-10-15, 2026-10-17, 4.4 GB each) were kept; the operator has not said they can go.

## Decision to settle first (ask a Fable advisor, then the operator only if still open)

Sequencing of inv-208 against 3b. inv-208's re-vendor touches `dialog_service.py`, `search.py` and the dataset form
(`parser-config-utils.ts`), which overlap the 3b slices F-Q-10, inv-199 and the `vision_patch_percentile` form field.
Options: re-vendor inv-208 as r35 first, then the 3b slices on top; or the 3b slices first. Also note the fork has
inv-207 (`1324e323c`, RC-32 deploy held by the operator), a candidate for the same re-vendor.

## The 3b slices (each its own reviewed slice; `revendor_r34_step3a_design.md` §8)

inv-179a/c; F-T-1 (the toggle re-enables TOC); F-SET-4; F-Q-10 Go request order (the Go golden runner does not
check tenant order); inv-198 add-chunk orphan image cleanup (`internal/service/chunk/chunk.go:1502-1546`, register
RC-11); inv-199 per-dialog bound; F-T-2 snapshot (M5); A2 (`GetChunk` 404 read as no chunk); the lab web dataset
form's `vision_patch_percentile` field (fork `parser-config-utils.ts:134`).

Reconcile first: `revendor_r34_enumeration.md:573` lists a wider set (F-SET-14/5/6/11, the inv-176 set) than design
§8. Settle which are open, already done, or dropped, with evidence, before the first slice.

Per slice: impact analysis (CodeGraph + Serena) → enumeration, reviewed → design, reviewed → implement in a
`/home/jo/rf/ragflow_go-<topic>` worktree (`codegraph init`, gitignored mountpoints) → pins with a shape table,
mutation-tested → `codex-code-reviewer` by tier, at most two rounds → register lab-status line, ledger checkpoint.

## Also open

- F5 lab test defect: `s3b/zz_s3b_classify_test.go` needs a build tag (it reaches paid production models).
- W6 f3: stand up `rf-chat-go` against the lab Go API, starting with the missing chat completions route.

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; every lab-data `--apply` needs an operator OK (lab
container restarts are cleared: "nothing active"); check no RUNNING ingestion before changing live sidecar files;
`python3 -B` always; no host pytest over `vision_sidecar/`; never change or touch `ragflow_p1` or its containers
(read-only probes are fine); never push. Clean code: no workarounds, no hard-coded caps, no hiding of problems.
