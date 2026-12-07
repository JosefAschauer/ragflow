# P-RC267 U11b: gN e2e on the live lab stack (2026-12-07)

The first step after U12's start (PLAN §3 U11b row), against the U12 deploy (`dc7968e27`, binary `52c0f452`,
`../u12_deploy/README.md`). Script `u11b_gn_e2e.py` (a scripted lab run; throwaway dataset of tcm-copy, lab Jina
encodes, page `.runtime/vision/capture/seam-mixed.pdf`, a page with an image).

**Verdict: PASS.** Every gN behaviour the row names was observed in run 2. Its one FAIL line is a defect in the
check, explained below.

## Run 1 (`run1/console.txt`): script crash, no product finding

Steps 0-4 and the cleanup (7) passed, and the throwaway was deleted and dropped. Then the script raised
`IndexError` at the task-stamp check: `sql()` called `strip()` on the mysql output, which removed the leading tab of
a row whose `task_type` is `""`. Steps 5 and 6 never ran. Fix: split on tabs without stripping, and read the stamp
as the last column.

## Run 2 (`run2/u11b_out.txt`, `run2/retrieval.json`): dataset `f41d9222…`

| step | observed |
|---|---|
| 0 | `MAX(knowledgebase.vision_generation)` 0; 16 collections |
| 1 g0 ingest | row `vision_generation` 0; parse COMPLETED, 1 chunk; `ragflow_{t}_{kb}_vision` 1 point; no `_g1_vision` |
| 2 delete document | g0 exact count 0 (the collection stays) |
| 3 V7 change on 0 points | `PUT` `vision_quantization` none→int8: code 0; `vision_generation` 0→1 and `fork_dataset_profile.settings_generation` 0→1 (one transaction); the g1 collection is not created by the bump |
| 4 g1 ingest | parse COMPLETED; `…_g1_vision` 1 point, int8 scalar quantization on `vision_dense`/`vision_late`; g0 still 0 (no new writes); the document's task row stamped `vision_generation` 1 |
| 5 retrieval | `/retrieval` code 0, 1 chunk `2b7d7cdeb3e1f909` with `vision_hit: true`, `source_branch: "vision+text"`, `doc_type_kwd: vision_page` and the vision payload's `grounded_image_id`/`grounded_bbox` (`run2/vision_hit_excerpt.json`). See "Step 5 evidence" |
| 6 others untouched (alive) | **FAIL as written**: see below |
| 7 dataset delete | g0 and g1 dropped, no owned collection left; every other collection's exact count equal to step 0's; `MAX(vision_generation)` 0; kb row gone |

**Step 6 is a check-design error.** It compared every collection whose name lacks the dataset id, which includes the
tenant-wide text collection `ragflow_{tenant}`. That collection holds the throwaway's text chunk by design:
406506 → 406507, +1 = the throwaway's one chunk. After the dataset delete, step 7 reads it back at 406506, and every
other collection is equal to the snapshot. The intent of step 6 (no other dataset's collection is touched) holds
for every vision collection at step 6, and for every collection at step 7. Not re-run: a third run would only
re-label this check.

## Step 5 evidence: the retrieval read g1

The chunk id alone proves nothing. The tenant text collection held the throwaway's text chunk too (step 6), so a
query that read generation 0 would still have returned it. What proves the vision branch read g1:
- `vision_hit = True` and `source_branch = "vision+text"` are set only in `_merge_vision_payload_into_ranked_chunk`
  (vendored `rag/nlp/search.py:489-492`), which merges the payload of a Qdrant vision point into the ranked chunk.
- The vision branch searches the per-dataset name at the dataset's current `vision_generation` (`search.py:289-303`,
  `get_vision_generations`), plus the tenant-wide legacy collection.
- At query time g0 had 0 points (step 4). The legacy collection's exact count was the same at step 0 and step 7,
  so the throwaway wrote no point there. The g1 collection held exactly one point.

So the merged vision point is the g1 point. (Process note: the advisor caught that the first wording of this row,
"g0 had 0 points, so no other source", ignored the text path.)

## Logs through U11b (16:47:10Z to about 17:00Z)

api / admin / ingestor: 150 / 60 / 112 lines. 0 `byte drift|traceback|panic`, 0 tab-separated `error` lines. The
`warn` lines are the known startup set only: 4 / 2 / 4, the same messages as the deploy window.

## Rollback validity after U11b

`MAX(vision_generation)` is 0 over every remaining knowledgebase row, so U12's rollback stays available (PLAN U12
row). The only bumped datasets were the two throwaways, and both are deleted.
