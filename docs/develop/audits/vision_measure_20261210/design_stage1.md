# Stage-1 comparison on stored vectors: design r0 (2026-12-10)

This is the follow-up named in `report.md` "Next". It is an offline comparison of stage-1 scorers on the vectors
already stored in qdrant-go. There is no re-encode and no write. CLAUDE.md "Measurements start with a one-page
design": this design is reviewed before any code.

## Hard facts (checked this session, read-only)

- **`vision_dense` is not one vector per point.** It stores up to 32 rows per point. The pooling is
  `pool_multivector_rows(late, max_rows=32)` (`vendor/rag/llm/vision_retrieval_model.py:782-803`):
  - the token sequence is cut into 32 contiguous groups;
  - each group's mean is L2-normalised;
  - a point with 32 tokens or fewer is stored unpooled, as a normalised copy of `vision_late` (`:789-791`).

  So stage 1 is MaxSim over at most 32 pooled rows. The report's "row mean is a sharper vector" sentence does not
  hold as written; the mechanism is restated below. Both vectors use Cosine with `max_sim` and HNSW off. The query
  is the stored M2 embedding (`res/emb/<qid>.npy`).
- **Tokens per pooled row vary by about 10×.** In an unfiltered 500-point scroll per collection (id order, so not
  representative; S1 recounts under the live filter):
  - pages: a median of 725-747 `vision_late` tokens, about 23 tokens per row;
  - TCM regions: a median of 74 tokens (about 2 per row), and 75 of 468 had 32 tokens or fewer;
  - music and Psychology regions: medians of 155 and 209.
- **U0, from the M2 rows only (`runs.jsonl`, `c.points[].scope` against `s1_ids`).** Stage-1 survival of (c)'s
  top-20 points, split by the scope of each (c) point:

  | dataset | (c) page points that survive | (c) region points that survive |
  |---|---|---|
  | TCM | **2 / 292 (0.007)** | 133 / 308 (0.43) |
  | music | **55 / 393 (0.14)** | 109 / 267 (0.41) |
  | Psychology | 136 / 218 (0.62) | 169 / 182 (0.93) |

  On all three datasets, the page points that MaxSim ranks high are the ones stage 1 drops. Region points are lost
  too (TCM 0.43), so depth is not ruled out.
- **Toolkit pooling.** `_toolkit_gaussian_pool` (`:869-878`) is `weighted_row_smoothing_same_length` over the same
  32 pooled rows, window 3, gaussian, then normalised. It is a function of the stored `vision_dense` rows. The
  wrapper falls back to the row mean silently when the toolkit is unavailable or raises (`:837`, `:849-853`).
  `visual_rag` imports in the lab image (goal doc, 2026-11-10), not on the host.
- **Transport cost.** A 500-point REST scroll with `vision_late` is 88 MB of JSON for TCM (0.4 s of server time)
  and 262 MB for music. TCM in full is about 270k points, so roughly 47 GB of JSON. `vision_dense` alone is at most
  32 rows per point. The harness container is capped at 6 GB of memory with a 1 GB tmpfs (`run_harness.sh`).

## Hypothesis, and what each candidate predicts

**H (mismatch):** stage 1 crowds out pages because a page is pooled about 23 tokens to a row while a region is
pooled about 2 to a row (or not at all). A region's stage-1 score therefore stays close to its MaxSim score, and a
page's is blurred.

**H0 (depth):** the pooled scorer is fine and 128 candidates are simply too few. If this is right, every scorer
loses pages and regions alike, and only k helps.

| Candidate | What changes | Under H | Under H0 |
|---|---|---|---|
| **R32** (baseline) | nothing: stored `vision_dense`, k 128 | the U0 numbers | the U0 numbers |
| **D** (depth ladder) | R32 with the prefetch limit k at 256, 512, 1024, 2048, also reported as a share of the points that pass the filter | page survival rises slowly, behind region survival | both rise together, and fidelity approaches 1 as k grows |
| **E24** (equal tokens per row) | rows(n) = min(32, ceil(n/24)) through the same `pool_multivector_rows`. Pages of 745 tokens or more are unchanged; regions are coarsened to the page ratio. This is the direct test of H. | page survival rises sharply at k 128, and region survival may fall | no gain over R32 |
| **G32** (toolkit gaussian) | gaussian smoothing over the stored 32 rows; the ratio is unchanged | no gain over R32 | no gain over R32 |
| **P** (page-gated) | stage 1 over page points only (R32 rows, filter plus `vision_scope_kwd` page) picks the top 128 pages; stage 2 runs over those pages' page, region and group points | fidelity rises; the stage-2 set is larger than 128 | gain only in line with its larger stage-2 set |

- **P is not a pages-only comparison** in the sense of design r2: its output space is all points, like (c). So
  (c) stays the reference. Its stage-2 set is larger than 128, so P is read against the D rung of matching set
  size, never against R32 at 128.
- Every candidate uses the live stage 2: the server's own `vision_late` MaxSim restricted to the candidate's
  stage-1 set (`HasId` plus the live condition), limit 20.
- E24 and G32 are scored client-side; R32, D and P run on the server.

**Decision rule, fixed before the run.** Questions are paired, and each comparison is reported as
improved / equal / worse counts per dataset.
- **H is supported** if, on TCM and music, E24 beats R32 at k 128 on (c) page-point survival and on Fidelity@20,
  and G32 does not.
- **H is refuted** if E24 is not above R32 on page-point survival on either dataset.
- The D ladder states the smallest k at which R32 matches E24's k-128 survival. If no rung up to 2048 matches it,
  the loss is the scorer, not the depth.
- **A loss on region-point survival under E24 is reported as a cost, not hidden.** Corner content lives in regions.
  Only the corner gold set (operator item) can weigh that cost against the page gain.
- Psychology is the internal control. Its gap is small (0.62 / 0.93), so any change there should be small.

## Measures (per candidate and dataset; never similarity)

- Stage-1 survival by point at each k. It is split by the scope of the (c) point, which is the discriminating
  number. It is also reported by page: the share of (c)'s top-20 pages that have any point in the stage-1 set.
- Fidelity@20 against (c), the M2 projection rule.
- The region share of the stage-1 top 20 and of the cascade top 20, which is the S3 analogue.
- Relevance controls: S1 (lead source-page hit@20) and C3 music page recall@20 (control only, F4b).
- Tokens per row of each (c) point and of each stage-1 point, as a covariate.

## Gates (a failure stops the run before any candidate number counts)

- **G1, the lab is unchanged.** Re-run (c) for every question. It must equal M2's (c) point for point, with ties
  at rank 20 broken by id as in M2. The collection `points_count` must equal M2's (270,473 / 4,103 / 3,165).
- **G2, pooling.** For every streamed point, `pool_multivector_rows(vision_late, 32)` must equal the stored
  `vision_dense` rows, with a maximum absolute difference of 1e-5 or less. This proves that E24 is computed from the
  same tokens the ingest pooled. Any mismatch stops the run.
- **G3, the client scorer.** Client-side MaxSim over the stored R32 rows must reproduce M2's `s1_ids` for every
  question as a set. Ties at rank 128 are broken by point id; a question whose score ties across rank 128 is flagged,
  not failed.
- **G4, stage 2.** The server's `vision_late` query restricted to the R32 128 must reproduce M2's (b) points in
  order for every question.
- **G5, the toolkit.** `visual_rag` must import in the container. G32's rows must differ from R32's on a sample,
  which rules out a silent fallback.

## Units

| Unit | Job | Output | Failure state | Depends on |
|---|---|---|---|---|
| U0 | Scope split of M2 survival | the table above (done) | — | — |
| S1 | `stage1cmp.py`, which imports harness helpers (condition, re-check, `point_record`, read-only transport) and starts through the `run_harness.sh` container flags. Preflight: G1-G5; the filtered point counts and token-count distribution per dataset; a music pilot in full; a TCM timing pilot of 2,000 points | `res/s1cmp_preflight.json` | A gate fails: stop, and the design is amended. TCM projected over 3 h: TCM E24 is "unavailable", and R32, D, G32 and P run without it (G32 needs only `vision_dense`) | design review |
| S2 | Run: one streaming pass per dataset (batches sized by the pilot). For every candidate and question, a running top 2048 per question, kept as ids, scope, page and token counts only; no vector array is kept. Then the server stage-2, D and P calls | `res/s1cmp.jsonl` | A failed call is excluded per question and counted. A time bound is hit: that dataset's client-side candidates are unavailable | S1 |
| S3 | Summary, `report_stage1.md`, the goal doc's "where the lab stands", and a ledger checkpoint | report | A partial S2: report only what completed | S2 |

- **The run reads only:** scroll, query and count through the harness's read-only transport.
- **It calls neither the encoder nor `/retrieval`.**
- **It writes nothing to qdrant-go.**
- **Host memory:** do not overlap it with a MemPalace hallway run.
- **Out of scope:**
  - GLIE and a trained page vector (they need fitting or a re-encode);
  - quantization;
  - the fused path (fused = (b) by `page_num`, M3).
