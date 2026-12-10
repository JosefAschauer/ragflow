# Stage-1 comparison on stored vectors: design r1 (2026-12-10)

This is the follow-up named in `report.md` "Next". It is an offline comparison of stage-1 scorers on the vectors
already stored in qdrant-go. There is no re-encode and no write. CLAUDE.md "Measurements start with a one-page
design": this design is reviewed before any code.

**r1** folds the sol review (`review_design_stage1_sol.md`, REVISE, F1-F8). The lead checked F2, F4 and F7 in
source (`vision_retrieval_model.py:786-803`, `qdrant_conn.py:204-216`, `vision_rag.py:661-675`):
- F1, the decision rule could not tell H from H0: the diagnosis is now a within-scope test, and the interventions
  are judged on total recovery;
- F2: E24 leaves pages untouched;
- F3: G3 has a score band;
- F4: storage ids;
- F5: P is read against R32 at its own set size;
- F6: failure states and budget;
- F7: the toolkit gate;
- F8: wording.

## Hard facts (checked this session, read-only)

- **`vision_dense` is not one vector per point.** It stores up to 32 rows per point.
  - The ingest writer (`task_executor.py:1669-1677`) calls `pool_multivector_toolkit`. With `vision_pool_strategy`
    auto and jina-v4, that resolves to row mean (`vision_retrieval_model.py:856-867`), which is
    `pool_multivector_rows(late, max_rows=32)` (`:782-803`):
    - the token sequence is cut into 32 contiguous groups;
    - each group's mean is L2-normalised;
    - a point with 32 tokens or fewer is stored unpooled, as a normalised copy of `vision_late` (`:789-791`).
  - Group points are written by `artifact_enrichment.py:1729-1743`, but the live filter (`IsEmpty
    artifact_group_kind`) excludes them.
  - Stage 1 is therefore MaxSim over at most 32 pooled rows. The report's "row mean is a sharper vector" sentence
    does not hold as written; the mechanism is restated below.
  - Both vectors use Cosine with `max_sim` and HNSW off.
  - The query is the stored M2 embedding (`res/emb/<qid>.npy`), whose rows are unit-norm.
- **Tokens per pooled row vary by about 10×.** In an unfiltered 500-point scroll per collection (id order, so not
  representative; S1 recounts under the live filter):
  - pages: a median of 725-747 `vision_late` tokens, about 23 tokens per row;
  - TCM regions: a median of 74 tokens (about 2 per row), and 75 of 468 had 32 tokens or fewer;
  - music and Psychology regions: medians of 155 and 209.
- **U0, from the M2 rows only (`runs.jsonl`, `c.points[].scope` against `s1_ids`; the reviewer reproduced it).**
  Stage-1 survival of (c)'s top-20 points, split by the scope of each (c) point:

  | dataset | (c) page points that survive | (c) region points that survive |
  |---|---|---|
  | TCM | **2 / 292 (0.007)** | 133 / 308 (0.43) |
  | music | **55 / 393 (0.14)** | 109 / 267 (0.41) |
  | Psychology | 136 / 218 (0.62) | 169 / 182 (0.93) |

  This already contradicts a scope-neutral loss. Pages that MaxSim ranks high are the ones stage 1 drops. Region
  points are lost too (TCM 0.43).
- **Ids.** `s1_ids` and the (b)/(c) records hold the payload `id`. Qdrant's point id is that string if it parses as
  a UUID, else `uuid5(NAMESPACE_URL, "ragflow:" + id)` (`qdrant_conn.py:204-216`). The harness keeps both.
- **Toolkit pooling.** `_toolkit_gaussian_pool` (`:869-878`) is `weighted_row_smoothing_same_length` over the same
  32 pooled rows, window 3, gaussian, then normalised. It is therefore a function of the stored `vision_dense` rows.
  - If the toolkit is unavailable or out of its version range (`is_toolkit_available`, `vision_rag.py:661-675`), or
    if pooling raises, the wrapper falls back to the row mean with a WARNING (`:837`, `:849-853`).
  - `visual_rag` imports in the lab image (goal doc, 2026-11-10), not on the host.
- **Transport cost.** A 500-point REST scroll with `vision_late` is 88 MB of JSON for TCM and 262 MB for music. TCM
  in full is about 270k points, roughly 47 GB of JSON. `vision_dense` alone is at most 32 rows per point.
- **Container.** The harness container is capped at 6 GB of memory and a 1 GB tmpfs. `HARNESS_TIMEOUT` defaults to
  7200 s (`run_harness.sh`).

## Hypothesis and controls

**H (ratio mismatch):** a point's stage-1 score falls further below its MaxSim score the more tokens each pooled row
averages. Pages, at about 23 tokens per row, are crowded out by regions at about 2.

**H0:** the stage-1 shortfall does not depend on tokens per row; the loss is depth alone.

**Diagnosis D1 (within scope, so no competition for slots between pages and regions).** Among the (c) top-20
region points, survival is taken as a function of tokens per row, in bins fixed before the run: ≤1 (unpooled),
1-4, 4-12, and >12.
- H predicts survival falls across the bins.
- H0 predicts it is flat.

D1 is computed for R32 only, from data S2 collects anyway. U0 is the across-scope form of the same test.

**Interventions, all judged on total recovery.** Every candidate uses the live stage 2: the server's own
`vision_late` MaxSim restricted to the candidate's stage-1 set (`HasId` on Qdrant ids, plus the live condition),
limit 20, with the re-check applied after the cutoff as for (b).

| Candidate | What changes | Stage-1 set |
|---|---|---|
| **R32** (baseline) | nothing: stored `vision_dense` | 128 |
| **D** (depth) | R32 with the prefetch limit at k 256, 512, 1024 and 2048, and at each question's P set size. Also reported as a share of the points that pass the filter | k |
| **E24** (equal ratio) | **pages keep their stored rows.** Every non-page point is re-pooled from `vision_late` with `pool_multivector_rows(late, rows)`, rows = min(32, ceil(n/24)). Regions with 24 tokens or fewer become one row, which is intended: the intervention is ratio equalisation, and it can only lower region scores | 128 |
| **G32** (toolkit gaussian) | gaussian smoothing of the stored 32 rows; the ratio is unchanged | 128 |
| **P** (page-gated) | stage 1 over page points only (R32 rows, filter plus `must_not vision_scope_kwd = region`, so a point without a scope counts as a page, as in `point_record`) picks the top 128; stage 2 runs over those pages' page and region points, enumerated from the scan's (`doc_id`, `page_num_int`) index | the set size, reported |

**Primary measures**, per dataset at k 128, paired by question:
- total stage-1 survival of (c)'s top-20 points;
- Fidelity@20 against (c), by the M2 projection.

**Decision rule, fixed before the run.** "X beats Y" means both of these hold:
- the mean of each primary measure is higher;
- improved > worse in the paired counts for each primary measure.

Questions with no (c) point in a scope are left out of that scope's split and counted.
- **E24 or G32 helps** if it beats R32 on TCM and on music. "Hurts" is the reverse. Anything else is
  **inconclusive** and is reported as such.
- **The depth equivalent** is the smallest D rung that beats or ties a helping candidate. If none up to 2048 does,
  that candidate does what depth cannot.
- **P is read only against D at its own per-question set size**, never against R32 at 128.
- **Per-scope survival is reported as a cost, not hidden.** Under E24, region-point survival can fall: slots move to
  pages even without H, because coarser regions score lower. That cost is why page survival alone decides nothing.
  Corner content lives in regions; only the corner gold set (operator item) weighs it.
- **Psychology** is reported with the same rule as a control dataset. It does not enter "helps".
- **If TCM E24 is unavailable** (S1 failure state), E24's verdict is "music only, partial" and makes no "helps"
  claim.

**Secondary measures:**
- per-scope survival;
- survival at every D rung;
- the region share of the stage-1 top 20 and of the cascade top 20 (the S3 analogue);
- S1 source-page hit@20 and C3 music page recall@20 (control only, F4b);
- tokens per row of every (c) point and stage-1 point.

Similarity is never used as an answer.

## Gates (a failure stops the run before any candidate number counts)

- **G1, the lab is unchanged.**
  - Re-run (c) for every question with M2's tie rule (id at rank 20). It must equal M2's (c) point for point, with
    M2's 3 TCM cutoff ties reproduced as ties.
  - `points_count` (270,473 / 4,103 / 3,165) is checked before and after each dataset's scan.
- **G2, pooling.** For every streamed point, `pool_multivector_rows(vision_late, 32)` must equal the stored
  `vision_dense` rows within 1e-5 (maximum absolute difference).
  - This presumes `vision_token_pool` none (design census) and normalised Jina rows, and it confirms both together.
  - Any mismatch stops the run. If TCM `vision_late` is not streamed, G2 holds on music, Psychology and the TCM
    pilot only, and is reported so.
- **G3, the client scorer.**
  - The scorer: a float64 sum over query rows of the max dot product against the stored rows. It is not the
    vendored `maxsim_score`, which strips zero rows and re-normalises.
  - At preflight, the server's R32 top-129 is fetched with scores for every question. The client's top 128 must
    equal it as a set, except for ids whose server score lies within 1e-4 of the server's rank-128 score.
  - Any other difference stops the run.
  - The client-side E24 and G32 cutoffs use the same id tie-break. Ids inside the band are recorded.
- **G4, stage 2.** The server `vision_late` query with `HasId` on the R32 128 Qdrant ids, followed by the re-check,
  must reproduce M2's (b) points in order for every question. Equal-score swaps are allowed, and nothing else.
- **G5, the toolkit.**
  - `is_toolkit_available()` must return true in the container.
  - G32 calls `_toolkit_gaussian_pool` directly, with no WARNING record (harness `Capture`) on any point.
  - Points with a single stored row are counted (smoothing leaves them unchanged).

## Units

| Unit | Job | Output | Failure state | Depends on |
|---|---|---|---|---|
| U0 | Scope split of M2 survival | the table above (done) | — | — |
| S1 | `stage1cmp.py`, which imports harness helpers (condition, re-check, `point_record`, read-only transport) and starts with `run_harness.sh`'s container flags and an explicit `HARNESS_TIMEOUT` per call. Preflight: G1, G3, G4 and G5; the filtered counts and token distribution; the music scan in full with G2, which sets the batch size from measured peak RSS (target ≤ 2 GB); a 2,000-point TCM pilot that projects TCM's scan time | `res/s1cmp_preflight.json` | A gate fails: stop, and amend the design. TCM projected over 3 h: TCM E24 is unavailable, and TCM runs R32, D, G32 and P from `vision_dense` only | design review |
| S2 | One scan per dataset, each a separate container call with its own timeout. Per batch: score every question and candidate, and keep a running top 2048 per question as ids, scope, page and token counts. No vector array is kept. Then the stage-2, D and P server calls | `res/s1cmp_<dataset>.jsonl`, written only after the dataset completes | A failed batch or call invalidates that dataset's client-side candidates; they are reported as unavailable, with the cause. An OOM kill leaves no file, which is the record; the dataset is re-run once with half the batch size, then reported as unavailable. A `points_count` change after the scan voids the dataset | S1 |
| S3 | Summary, `report_stage1.md`, the goal doc's "where the lab stands", and a ledger checkpoint | report | A partial S2: report only what completed | S2 |

- **The run reads only:** scroll, query and count through the read-only transport.
- **It calls neither the encoder nor `/retrieval`.**
- **It writes nothing to qdrant-go.**
- **Host memory:** do not overlap it with a MemPalace hallway run.
- **Out of scope:**
  - GLIE and a trained page vector (they need fitting or a re-encode);
  - quantization;
  - the fused path (fused = (b) by `page_num`, M3).
