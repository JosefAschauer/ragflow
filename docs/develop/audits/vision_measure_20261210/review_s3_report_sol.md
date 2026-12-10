# S3 report review: commit 5593568649 (sol)

Reviewer: codex gpt-6.2-sol (profile: default), Codex CLI 0.176.0, `-s read-only`, exit 0. Raw stream not kept here. Section A is the Codex final report verbatim; section B is post-run verification against the committed res/ and inputs/ files (no writes).

## A. Codex report (verbatim)

## Impact checked

| Unit | Tool | Inputs and downstream use |
|---|---|---|
| `s3_analysis.py` | CodeGraph `node`, `callers`, `callees`; committed source | `main` and `jl` read the candidate rows, scan checkpoints, M2 runs and controls, label inputs, D1 rows, and query embedding shapes. `surv`, `fid`, `paired`, `compare`, `mean`, and `r4` feed the primary verdicts. `dedup_pages` feeds the label controls. `spearman`, its nested `ranks`, and `sign_count` feed D1. |
| `stage1cmp.py` and `harness.py` | CodeGraph `node`, `callees`; source reads | `s2_checkpoint`, `top_ranked`, `ranked`, `rank_of`, and `band_ids` produce the ordered lists, exact ranks, and bands. `_server`, `p_set`, `survival`, `fidelity`, `region_share`, and `_vision_pages` establish candidate membership and metrics. `d1`, `d1_bin`, and `maxsim` produce the score gaps. S3 consumes their committed outputs. |
| `res/s3_summary.json`, reports, goal, ledger, and reference contracts | Git, source reads, read-only Python checks | Checked 360 report table entries against the summary at displayed precision. Independently checked scope denominators, cutoff membership, D1 bin summaries, tie-aware Spearman, and page–region reads against the committed inputs. |

The primary verdicts hold. E24 helps, G32 hurts, and P beats D@P on TCM and music. The depth-equivalent calculation and scope exclusions are correct. `heap[:128]` is valid for the reported top-128 measures. The checkpoint lists are ordered and the R32 client and server sets agree on all 83 questions. I did not run the analysis writer or any service.

## Findings

1. **UNIT** Cutoff-band check and G32 report. **VERDICT** Medium · VERIFIED. **REASON** The check treats each in-band reference point as a possible gain or loss without checking membership or whether a swap is possible. Each of the four flagged G32 reference points already occupies rank 128 and is the only point in its band. The stated improvements to 1–8 on music and 0–5 on Psychology cannot occur through those bands. **EVIDENCE** The committed heaps show a singleton band and no in-band point below rank 128 on each flagged question. **SCOPE** Cutoff calculation, summary, and report paragraph. [Calculation](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/s3_analysis.py:218) · [Report](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/report_stage1.md:65)

2. **UNIT** D1 read (i). **VERDICT** Medium · VERIFIED. **REASON** The loop gives a question one vote per adjacent populated-bin contrast, and the report labels those votes as distinct questions. It also reads bins that the design excludes, including TCM’s unpooled arithmetic control. **EVIDENCE** The published 27, 16, and 12 contrasts come from 23, 14, and 10 distinct questions. Applying the five-point bin threshold changes the TCM signs from 26–1 to 21–1 and music from 16–0 to 14–0. **SCOPE** D1 contrast eligibility and aggregation, summary, and report. [Design](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/design_stage1.md:87) · [Calculation](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/s3_analysis.py:327) · [Table](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/report_stage1.md:189)

3. **UNIT** D1 interpretation in the report, goal, and ledger. **VERDICT** Medium · VERIFIED. **REASON** The music comparison uses a broad `t > 12` bin. Similar medians in that bin do not control for `t`, establish equal gaps, or isolate the effect of pooling on survival. The report also says every page has `t > 12`, though one music page falls below the cutoff. **EVIDENCE** Music’s pooled normalized means are 0.1719 and 0.1736. The paired median difference is 0.0052 with 14 positive and 7 negative signs. The results are consistent with H as a score-gap association. **SCOPE** D1 interpretation in the three documents. [Report](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/report_stage1.md:198) · [Goal](/home/jo/rf/ragflow_go/docs/develop/vision_rag_goal.md:64) · [Ledger](/home/jo/rf/ragflow_go/docs/develop/go_migration_execution.md:13)

4. **UNIT** E24 depth result in the goal. **VERDICT** Medium · VERIFIED. **REASON** “Matches depth 1024” implies parity on music. D1024 beats E24 under all four rule conditions. The TCM result covers the four measured rungs, while the goal says “every depth up to 2048.” **EVIDENCE** On music, D1024 has means of 0.8212 and 0.8331 against E24’s 0.8106 and 0.8111, with paired wins of 11–9 and 10–6. **SCOPE** Goal wording. [Goal](/home/jo/rf/ragflow_go/docs/develop/vision_rag_goal.md:58) · [Depth table](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/report_stage1.md:76)

5. **UNIT** E24 region-cost statement. **VERDICT** Low · VERIFIED. **REASON** “None on TCM or music” overstates the pooled gains. Some questions lost region survivors. **EVIDENCE** The same report records 10 worse questions on TCM and one on music. **SCOPE** Report result and per-scope interpretation. [Result](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/report_stage1.md:20) · [Scope table](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/report_stage1.md:113)

6. **UNIT** Secondary-measure reporting. **VERDICT** Low · VERIFIED. **REASON** The report leaves P’s stage-1 top-20 region share blank without distinguishing the page gate from the expanded set. The gate’s share is zero on all 83 questions and the expanded set has no stage-1 ranking. The depth table also stops at Psychology D256 without pointing to the remaining survival values, and the report does not explain the missing D@P tokens-per-row measure. Finally, C3 is described as single-label even though its gold sets contain up to ten pages per question. **EVIDENCE** P records 20 page-gate hits per question. Psychology’s remaining D-rung survival means are 0.9625, 0.9975, and 1.0000. C3 divides by the full gold set. **SCOPE** Secondary summary and report. [P output fields](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/stage1cmp.py:977) · [C3 calculation](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/s3_analysis.py:252) · [Report](/home/jo/rf/ragflow_go/docs/develop/audits/vision_measure_20261210/report_stage1.md:132)

**Overall verdict — ACCEPT WITH FIXES.**


## B. Post-run verification and additions

- F1 confirmed: every band at 128 (G32 music lead-mus-15/19, Psychology lead-psy-08/15; E24 music lead-mus-07/14)
  holds only the rank-128 point; rank 129 lies more than 1e-4 below in each case. No tie exists, nothing can flip.
  "R32 still leads" and "neither question can flip" hold, but "could change by one point" and "at most 1-8 / 0-5"
  describe an impossible flip.
- F2 confirmed: 23/14/10 questions behind 27/16/12 contrasts. On readable bins only (n >= 5, excluding t <= 1):
  contrasts TCM 21-1, music 14-0, Psychology 10-2; once per question 21-1, 14-0, 8-2. Majority holds; the H reading
  is unchanged.
- F4 confirmed from the ladder output. F5 confirmed; in addition TCM per-question mean region survival falls
  (0.5176 -> 0.5069) while pooled rises, so report_stage1.md:20 "region survival rises" contradicts :123 ("even")
  and Next item 1.
- Added (Low, VERIFIED): four cells double-rounded against the record the script asserts:
  report_stage1.md:79 TCM D512 Fidelity@20 0.386 (mean 0.385499..., record 0.385); :83 music D512 Fidelity@20 0.585
  (0.584485..., record 0.584); :86 Psychology D256 survival 0.898 (0.8975, record 0.897; contradicts the convention
  stated at :41); :118 music E24 region pooled 0.832 (222/267 = 0.83146). Scope: those report cells only.
- Checked clean: decision rule (strict mean, improved > worse, both measures), verdict logic, depth-equivalent
  order, P vs D@P, scope exclusion counts, Spearman average-rank ties, heap[:128] (top_ranked sorts by (-score, id),
  stage1cmp.py:106), all primary/ladder/P/scope/secondary table cells other than the above, D1 bin table and the
  1,660-point total, rung shares, goal-doc survival and fidelity figures.
