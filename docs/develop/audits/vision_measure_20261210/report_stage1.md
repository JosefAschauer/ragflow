# Stage-1 comparison: S3 report (2026-12-10)

This is S3 of `design_stage1.md` r2. It applies the design's decision rule, fixed before the run, to the S2 outputs
(`record_stage2.md`). It ran offline: `s3_analysis.py` reads the committed `res/` files only and writes
`res/s3_summary.json`. Every number below comes from that file. No container ran, and qdrant-go was not touched.

All measures are **agreement with exhaustive MaxSim (c)**, not relevance. Survival is the share of (c)'s top-20
points inside the stage-1 set. Fidelity@20 is the share of (c)'s pages that the cascade's 20 points reach, by the
M2 projection. Neither says whether a page answers the question. Only the corner gold set (operator item) does that.

## Result

- **E24 helps.** It beats R32 (today's stage 1, `D128`) on TCM and on music under all four conditions of the rule.
  It also beats R32 on Psychology, the control.
  - **TCM:** E24 beats every D rung up to 2048. On TCM, re-pooling regions to about 24 tokens per row does what
    16× the depth does not. D2048 is 0.77 % of TCM's filtered points.
  - **music:** the depth equivalent is **D1024** (25 % of music's filtered points). E24 beats D512, and it does not
    beat D1024.
  - **Psychology (control):** the depth equivalent is D256.
  - **Cost to regions:** clear on Psychology (0.929 → 0.824 pooled; 2 questions improved, 11 worse). On TCM the
    paired count is even (11-10; pooled 0.432 → 0.471, per-question mean 0.518 → 0.507). On music regions gain
    (28-1).
- **G32 hurts.** R32 beats toolkit gaussian smoothing on TCM, on music, and on Psychology. Smoothing the stored
  rows keeps their tokens-per-row ratio, and it loses a little everywhere.
- **P (page-gated stage 1) beats D at its own set size** on TCM and on music. On Psychology neither beats the
  other. P's set is large on TCM (median 1,749 points, range 555-2,885). Its cost is that set size.
- **D1, normalised by query rows and read per question, is consistent with H** as a score-gap association.
  - In most questions the gap grows with tokens per row, and pages show a larger gap than regions.
  - On music, in the t > 12 bin (median t 23.3 for both scopes), the normalised gaps of pages and regions are close
    (0.174 and 0.172), with a scope residue (14-7 per question). Most of the page-region difference goes with t.
  - It does not show that the gap causes the survival loss. D1 is a mechanism check, and it judges no
    intervention.

What this does **not** show: whether E24 or P finds more answers. Survival and Fidelity@20 measure agreement with
(c). E24's region cost on Psychology, and any corner content E24 loses, can only be weighed with the corner gold set.

## Integrity (asserted by `s3_analysis.py`)

- Every row has `errors == {}`, all nine candidates, and a (c) denominator of 20. `D@P` set size equals P's on
  every question. D128 reproduces M2's (b) on every question.
- All 27 raw-mean cells in `record_stage2.md` are reproduced. The record prints Psychology D1024 survival 0.9975
  as 0.997. This report keeps the record's 3-place values where a mean ends in 5 (Psychology R32 survival 0.7625
  as 0.762, P 0.9225 as 0.922). The 4-place values are in `res/s3_summary.json`.
- U0's per-scope counts are reproduced from D128 (TCM 2/292 pages and 133/308 regions, and the other datasets
  likewise). Mean D128 Fidelity@20 equals M2's `fidelity20_b_vs_c`.
- **Survival sources** (`record_stage2.md`): the D rows use the server's stage-1 set, E24 and G32 the client rank
  ≤ 128, and P its Qdrant id set.
- The secondary label measures reproduce M2 for (b) and (c): S1 lead source-page hit@20 matches
  `supplement.json`, C3 matches `summary.json`, and D128's S1 equals (b)'s.

## Primary measures and the decision rule

Each cell reads X / R32 mean, then the paired counts as improved-worse=equal. Survival is compared per question on
integer survivor counts.

| dataset | candidate | survival | survival paired | Fidelity@20 | fidelity paired | beats R32 | R32 beats it |
|---|---|---|---|---|---|---|---|
| TCM (30) | E24 | 0.467 / 0.225 | 26-2=2 | 0.522 / 0.329 | 24-5=1 | **yes** | no |
| TCM | G32 | 0.212 / 0.225 | 2-6=22 | 0.310 / 0.329 | 2-7=21 | no | **yes** |
| music (33) | E24 | 0.811 / 0.248 | 32-0=1 | 0.811 / 0.307 | 30-0=3 | **yes** | no |
| music | G32 | 0.232 / 0.248 | 1-9=23 | 0.292 / 0.307 | 5-11=17 | no | **yes** |
| Psychology (20, control) | E24 | 0.895 / 0.762 | 16-2=2 | 0.907 / 0.808 | 13-4=3 | yes | no |
| Psychology | G32 | 0.740 / 0.762 | 0-7=13 | 0.784 / 0.808 | 0-7=13 | no | yes |

- **E24: helps.** It beats R32 on TCM and on music.
- **G32: hurts.** R32 beats it on TCM and on music.

**Tie band at rank 128.** A band of one id is the rank-128 point alone: there is no tie and nothing can swap.
Tied bands (two ids within 1e-4) occur for E24 on 10 TCM questions and 1 music question, and for G32 on 8 TCM,
3 music and 2 Psychology questions. No (c) point sits in any tied band, so no paired outcome can flip.

### E24's depth equivalent

E24 is compared with each D rung (the server's own stage-1 set at k), using the same rule. Each cell reads E24 /
rung mean, then paired counts.

| dataset | rung (share of filtered points) | survival | paired | Fidelity@20 | paired | E24 beats it |
|---|---|---|---|---|---|---|
| TCM | D256 (0.10 %) | 0.467 / 0.262 | 26-3=1 | 0.522 / 0.359 | 23-6=1 | yes |
| TCM | D512 (0.19 %) | 0.467 / 0.302 | 24-4=2 | 0.522 / 0.385 | 21-5=4 | yes |
| TCM | D1024 (0.38 %) | 0.467 / 0.350 | 19-9=2 | 0.522 / 0.438 | 16-10=4 | yes |
| TCM | D2048 (0.77 %) | 0.467 / 0.400 | 15-11=4 | 0.522 / 0.482 | 15-12=3 | yes |
| music | D256 (6.3 %) | 0.811 / 0.348 | 31-2=0 | 0.811 / 0.405 | 30-1=2 | yes |
| music | D512 (12.5 %) | 0.811 / 0.530 | 28-3=2 | 0.811 / 0.584 | 27-2=4 | yes |
| music | D1024 (25.1 %) | 0.811 / 0.821 | 9-11=13 | 0.811 / 0.833 | 6-10=17 | **no** |
| music | D2048 (50.1 %) | 0.811 / 0.986 | 0-30=3 | 0.811 / 0.986 | 0-28=5 | no |
| Psychology | D256 (8.2 %) | 0.895 / 0.897 | 6-6=8 | 0.907 / 0.928 | 5-7=8 | **no** |

- **TCM:** E24 beats every rung up to D2048. On TCM it does what depth cannot, up to 2048. The margin narrows with
  depth: at D2048, survival is 15-11 and fidelity is 15-12.
- **music:** the depth equivalent is **D1024**.
- **Psychology (control):** the depth equivalent is D256. Its rows for D512-D2048 (E24 loses each: survival
  1-14, 0-17, 0-17) are in `res/s3_summary.json`.
- "Beats every rung" is relative to the dataset's size. On TCM, D2048 is under 1 % of the points; on music, D1024
  is a quarter of them.

### P against D at its own set size

| dataset | P set size: median (min-max) | survival P / D@P | paired | Fidelity@20 P / D@P | paired | verdict |
|---|---|---|---|---|---|---|
| TCM | 1,749 (555-2,885) | 0.668 / 0.393 | 23-6=1 | 0.637 / 0.483 | 20-8=2 | **P beats D@P** |
| music | 447 (363-702) | 0.815 / 0.492 | 28-3=2 | 0.801 / 0.545 | 28-3=2 | **P beats D@P** |
| Psychology | 255.5 (232-287) | 0.922 / 0.895 | 10-4=6 | 0.904 / 0.924 | 7-7=6 | neither |

- P is not read against R32 at 128. It has no depth equivalent.
- No verdict ranks P against E24. Both are judged by the rule only against their own baseline.
- Descriptively, E24 reaches a similar mean on music at 128 points, and a lower one than P on TCM. P's TCM figure
  needs a median 1,749-point stage 2.

## Per-scope survival (the cost to regions)

Pooled over questions: survivors / (c) points of that scope. In brackets, the questions with no (c) point in that
scope; they are left out of the split.

| dataset | scope | R32 | E24 | G32 | P | D@P | E24 against R32, per question (improved-worse=equal) |
|---|---|---|---|---|---|---|---|
| TCM | page (1 left out) | 2/292 (0.007) | 135/292 (0.462) | 2/292 (0.007) | 235/292 (0.805) | 17/292 (0.058) | 25-0=4 |
| TCM | region | 133/308 (0.432) | 145/308 (0.471) | 125/308 (0.406) | 166/308 (0.539) | 219/308 (0.711) | 11-10=9 |
| music | page | 55/393 (0.140) | 313/393 (0.796) | 53/393 (0.135) | 353/393 (0.898) | 141/393 (0.359) | 33-0=0 |
| music | region (1 left out) | 109/267 (0.408) | 222/267 (0.831) | 100/267 (0.375) | 185/267 (0.693) | 184/267 (0.689) | 28-1=3 |
| Psychology | page | 136/218 (0.624) | 208/218 (0.954) | 130/218 (0.596) | 217/218 (0.995) | 180/218 (0.826) | 18-0=2 |
| Psychology | region (1 left out) | 169/182 (0.929) | 150/182 (0.824) | 166/182 (0.912) | 152/182 (0.835) | 178/182 (0.978) | 2-11=6 |

- **E24's clear region cost is on Psychology,** the dataset where R32 already kept 93 % of (c)'s regions.
- **On TCM, E24's region survival is even** (11-10=9; pooled 0.432 → 0.471, per-question mean 0.518 → 0.507).
  Under R32 the stage-1 set is almost all small, nearly unpooled region crops (median 1.28 tokens per row, region
  share 0.999). Under E24 its region share falls to 0.750.
- **On music, E24's region survival rises sharply** (28-1, one question worse). Music's (c) regions are large: their R32 rows hold a
  median of 23.0 tokens, about a page's ratio. They were crowded out with the pages.
- **P and depth keep more regions than E24 on TCM.** On music, E24 keeps more regions than P or D@P.
- The design's warning holds: E24 moves slots from regions to pages even without H. Page survival alone decides
  nothing, and these splits are reported as a cost. Corner content lives in regions, and only the corner gold set
  weighs it.

## Secondary measures

| dataset | measure | R32 | E24 | G32 | P | D@P | (c) |
|---|---|---|---|---|---|---|---|
| TCM | region share of the cascade top 20 | 0.997 | 0.667 | 0.997 | 0.493 | 0.972 | — |
| TCM | region share of the stage-1 top 20 | 1.000 | 0.620 | 1.000 | 0 (gate) | 1.000 | — |
| TCM | region share of the stage-1 set of 128 | 0.999 | 0.750 | 0.999 | — | — | — |
| TCM | stage-1 tokens per row, median | 1.28 | 20.75 | 1.28 | unavailable | — | — |
| TCM | S1 lead source-page hit@20 (n=20) | 0.65 | 0.75 | 0.60 | 0.80 | 0.75 | 0.90 |
| TCM | C3 captured page recall@20 (n=3) | 0.00 | 0.00 | 0.00 | 0.00 | 0.083 | 0.083 |
| music | region share of the cascade top 20 | 0.856 | 0.405 | 0.865 | 0.335 | 0.689 | — |
| music | region share of the stage-1 top 20 | 0.974 | 0.383 | 0.979 | 0 (gate) | 0.974 | — |
| music | region share of the stage-1 set of 128 | 0.965 | 0.452 | 0.969 | — | — | — |
| music | stage-1 tokens per row, median | 1.34 | 23.31 | 1.34 | unavailable | — | — |
| music | S1 lead source-page hit@20 (n=20) | 0.50 | 0.80 | 0.50 | 0.75 | 0.55 | 0.85 |
| music | C3 captured page recall@20 (n=11) | 0.133 | 0.433 | 0.120 | 0.374 | 0.241 | 0.433 |
| Psychology | region share of the cascade top 20 | 0.608 | 0.440 | 0.633 | 0.423 | 0.520 | — |
| Psychology | region share of the stage-1 top 20 | 0.885 | 0.393 | 0.900 | 0 (gate) | 0.885 | — |
| Psychology | region share of the stage-1 set of 128 | 0.893 | 0.430 | 0.901 | — | — | — |
| Psychology | stage-1 tokens per row, median | 6.28 | 22.66 | 6.25 | unavailable | — | — |
| Psychology | S1 lead source-page hit@20 (n=20) | 0.75 | 0.80 | 0.75 | 0.75 | 0.75 | 0.75 |

- **(c)'s region share of its top 20** (`report.md`): TCM 0.513, music 0.405, Psychology 0.455. E24's cascade top
  20 moves from R32's share to about (c)'s.
- **D rungs:** the stage-1 top 20 is the same at every k, so its region share does not change with depth. The
  cascade top 20 at D256-D2048 is in `res/s3_summary.json`.
- **P's stage-1 top 20** is pages only by construction of the gate, so its region share is 0.
- **S1 and C3 are controls only** (design F4b). S1 is one source page per question. C3's captured gold sets hold
  1 to 10 pages per question, with n=11 on music and n=3 on TCM. Neither is a stage-1 relevance measure.
  Psychology has no captured gold.
- **Unavailable:**
  - tokens per row of P's stage-1 points: the checkpoint `meta` covers only heap and (c) ids;
  - stage-1 tokens per row and the 128-set region share for the D rungs above 128 and for D@P: the heap is
    client-ranked by R32, and those sets are the server's (G3 bounds them only at 128).
- **Tokens per row of the (c) points under R32, median:** TCM page 23.3 and region 3.2; music page 23.3 and
  region 23.0; Psychology page 22.7 and region 7.8.

## D1: the score gap against tokens per row (mechanism check)

D1's gap is MaxSim(`vision_late`) − MaxSim(R32 rows) for each (c) top-20 point (`res/s1cmp_d1.jsonl`). The S1
caveat applies: the gap is a sum over query rows, which run from 9 to 146 (median 27). S3 divides each gap by its
question's query rows (`res/emb/<qid>.npy`). It then reads per question, as sign counts across questions. The
reading and the predictions are fixed in the `s3_analysis.py` docstring:
- **H predicts:**
  - (i), (ii) and (iii) mostly positive;
  - at equal t, the page-minus-region difference in (iv) small beside (ii)'s.
- **H0 predicts** no majority sign in (i)-(iii).

**Normalised gap, mean per bin** (n in brackets; bins under 5 points are not read):

| dataset | scope | 1<t≤4 | 4<t≤12 | t>12 |
|---|---|---|---|---|
| TCM | region | 0.112 (204) | 0.159 (98) | (4, unread) |
| TCM | page | — | — | 0.273 (292) |
| music | region | (2, unread) | 0.128 (114) | 0.172 (151) |
| music | page | — | (1, unread) | 0.174 (392) |
| Psychology | region | 0.082 (6) | 0.159 (169) | 0.185 (7) |
| Psychology | page | — | — | 0.205 (218) |

**Per-question reads** (positive-negative of n questions):

| read | TCM | music | Psychology |
|---|---|---|---|
| (i) regions: highest minus lowest readable t bin, once per question | 21-1 of 22 | 14-0 of 14 | 8-2 of 10 |
| (ii) pages minus regions | 29-0 of 29 (median 0.152) | 29-3 of 32 (median 0.028) | 19-0 of 19 (median 0.052) |
| (iii) Spearman of gap against t, sign | 30-0 of 30 (median ρ 0.82) | 30-3 of 33 (median ρ 0.44) | 20-0 of 20 (median ρ 0.60) |
| (iv) t > 12: pages minus regions | 2-1 of 3 (unread) | 14-7 of 21 (median 0.005) | 5-2 of 7 |

- (i), (ii) and (iii) are positive in most questions on every dataset. H0's prediction fails on these reads.
- (i) uses only region bins readable on that dataset (at least 5 points) and never the t ≤ 1 control. This
  amends the pre-run definition after the first read (review F2). The first definition, which used adjacent
  contrasts over all bins, gave 26-1, 16-0 and 10-2. The conclusion is the same either way.
- **(iii) does not separate t from scope:** all pages but one (music lead-mus-01, t 6.5) have t > 12. (iv) does, on
  music, where the t > 12 regions have the same median t as the pages (23.3).
  - There the normalised gap is 0.172 for regions against 0.174 for pages.
  - The within-question page-minus-region median is 0.005, against 0.028 across all t in (ii).
  - A scope residue remains (14-7). The t > 12 bin is wide, so this reads as most of the page-region difference
    going with t, not as t alone.
- On TCM and Psychology, the t > 12 regions sit lower (median t 14.8 and 12.5), and n is 3 and 7, so (iv) is not
  read there.
- **What D1 does and does not show:**
  - It is consistent with H: a point's stage-1 score falls further below its MaxSim score the more tokens each
    pooled row averages.
  - It does not show that this shortfall alone causes the survival loss. Stage-1 competition also depends on the
    score levels.
  - E24's gain is not evidence for H either. The design says slots move to pages even without H.

## Exclusions and denominators

- **Questions:** 30 TCM, 33 music, 20 Psychology. There are no failed calls and no excluded questions in the primary
  measures.
- **Scope splits:** one question per dataset has no (c) point in one scope (TCM page, music region, Psychology
  region). It is left out of that split only.
- **D1:** 1,660 (c) points. The t ≤ 1 bin (TCM, n=2) is the arithmetic control: gap 0 (G3).

## What this does not show (carried, and new)

- **Relevance.** Every primary measure is agreement with (c). The corner gold set (C4) is still the operator's
  item, and it is the only route to weighing E24's region cost and any lost corner detail.
- **Cost of E24 in production terms:**
  - It is a re-pool of every non-page point's `vision_dense` from `vision_late`: a write to every region point, or an
    ingest change.
  - The rows per region point change (`min(32, ceil(n/24))`), so storage shrinks for regions.
  - None of this was measured. The run only simulated E24 on the client.
- **E24 at other ratios.** Only 24 tokens per row was tested, a ratio near the pages' median (about 23). No sweep
  was run.
- **The answer stage.** No VLM answer and no rerank were run. Fused = (b) by `page_num` (M3), so the fused path was
  not re-measured.
- **Carried caveats:**
  - `page_sparse` is unknown;
  - the fused `positions` two-page span is unchecked;
  - TCM C3 has n=3.

## Next

1. **Operator item:** the corner gold set (C4), now with E24's region cost as the question to settle (Psychology
   2-11), and the same check on TCM's regions (even at 11-10).
2. A decision on E24 needs that set. It also needs the write path for E24 (a re-pool migration of region
   `vision_dense` against an ingest change) to be designed and reviewed. No code is proposed here.
3. U7-U9 per decision B.
