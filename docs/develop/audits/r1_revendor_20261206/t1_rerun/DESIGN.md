# RC-389 T1 oracle re-run after R1: design (2026-12-06)

Re-runs `p_parsers_20261202/oracle_t1/` (O1-O4 and the three bite checks) on the deployed lab after R1
(`69bbc96e3`, deployed 14:46Z), which carries the prod RC-389 fix (`pn + 1` on placeholder figure boxes; W3).
The oracle side (`vision_sidecar/harness/oracle.sh`, main checkout) runs the same R1 vendor.

## States and controls

- **Pre-R1 control:** the 2026-12-02 exports (`oracle_t1/o1e/{oracle,lab}/text_points.json`, the old stub
  transcripts): page-2 figure at `position_int` `[[1, 104, 522, 1768, 2004], [2, 72, 379, 458, 469]]`, both prompts
  with ALPHAMARK context.
- **Post-R1:** new lab datasets per case (fresh ids), the oracle re-seeded from the new lab rows.
- Same fixture (`t1-figures.pdf`, sha256 `0f6d883a…`), same stub scripts, same compare flags. Tenant defaults per
  case take the shape of the old `seed.json` tenant blocks, but the ids are the re-bootstrapped rows: the 12-02
  teardown dropped `tenant_model` `73068b42…` (the OpenRouter `t1-vlm` model row), so `tenant_llm_id` /
  `tenant_img2txt_id` are re-read from `tenant_model` after bootstrap (O1/O3 still resolve by id; O2 by composite
  name, no `tenant_img2txt_id`).
- Order per case: set defaults → lab parse → oracle (it reads `user_tenant` when it seeds) → compare. Cases run one
  at a time.
- Zero cost is checked at runtime: before the first parse, the running ingestor's `fork_sidecar.chat_model` is
  `stub` and both new instances' `base_url` is the stub's; after each run, the stub request count equals the figure
  calls expected (2; O4 6).

## Claims and the number that proves each

| # | Claim | Evidence |
|---|---|---|
| C1 | Lab equals the fork oracle after R1 (O1, O2, O3) | `oracle_compare.py`: 3 points and 9 vectors checked on each side (count floors, so two empty exports cannot pass), 0 payload mismatches, vectors exact, collections ok; equal stub request multisets |
| C2 | The deployed output is corrected: the beta figure's first box carries page 2 | `position_int` of the chunk identified by the beta caption text, lab side, against the pre-R1 control (`[[1, …], [2, …]]`). Claimed as an output change, not attributed to the `pn + 1` writer alone (lab = oracle says nothing about the fix: same vendor) |
| C3 | Each figure's prompt carries its own context (the D10 gap of 12-02) | the stub's raw bodies (`.runtime/chat-stub/transcripts/<run>.bodies.jsonl`): one prompt contains ALPHAMARK and not BETAMARK, the other BETAMARK and not ALPHAMARK (the stub takes the first matching rule, so hit counts alone do not prove it); the alpha-caption chunk holds DESC-ALPHA and the beta-caption chunk DESC-BETA. Pre-R1 control: both 12-02 O1 bodies carry ALPHAMARK and no BETAMARK |
| C4 | The crop sent to the model for the beta figure is the page-2 chart | decode the image of the BETAMARK request body (lab run), view it and count its bars (beta chart 5 bars, alpha 4; `make_t1_figure_pdf.py`); its request hash is in the oracle run's multiset too. Lab MinIO objects stay unread: the claim is about the crop sent to the model |
| C5 | O4 failure path unchanged: fails without hang, fork message beside the code | parse FAILED within the bound; task log line with the injected 500 and `parser_failure` |
| C6 | Bite checks still bite | o1s/o2s/o3s: both figure chunks present, each caption's chunk holds exactly the swapped (o3s: changed default) description, the text point equal to the oracle's |
| C7 | RC-477: no residual sideways fire on the T1 fixture | `sideways_line_structure` on the parser's own raster (zoomin 3 = 216 dpi) is false on both upright pages, with a positive control (the same page turned 90° fires); the oracle log (INFO reaches `oracle_run.log`) has no `upright_sideways_raster: … rotate` line. The lab child discards stdout/stderr (`canonical.py:666-669`), so the lab log cannot show it; the lab side rests on lab = oracle text and positions |

Swapped scripts (reconstructed: the 12-02 lab specs were not stored, only their outcome): o1s/o2s
`ALPHAMARK→DESC-BETA, BETAMARK→DESC-ALPHA`; o3s default `DESC-OTHER`. With C3 holding,
the swap now also shows a description on the wrong figure, not only changed content.

## Not in scope

- Lab MinIO objects (credential read refused on 12-02; not retried). C4 rests on oracle objects + request hashes.
- The two code-edit bite checks (they need edits on the live-mounted sidecar).

## Preconditions and cleanup

- Preflight before each parse/oracle run: 0 RUNNING `ingestion_task`; open `task` rows only the known idle markers.
- Re-bootstrap the throwaway tenant `t1-oracle@lab.invalid` (instances were dropped on 12-02); defaults by SQL per case.
- Cleanup as on 12-02: delete the datasets through the API, teardown instances, reset the default columns, verify
  0 rows/points; no oracle container left.

Request multisets differ from the 12-02 hashes by design (new context, new crop); only lab = oracle counts. A
failed O1 with stub misses is first a fixture question: read the prompt in the stub bodies before concluding.
If C1 fails, stop. If C2 or C3 fails while C1 holds, the fix is not on the deployed path (or the fixture does not reach it): stop and
diagnose before recording.

## Review

sol r1 (`review_sol_design_r1.md`): SHIP WITH FIXES; all six findings taken into the claims table above (count
floors C1, output-only wording C2, raw-body markers C3, decoded beta crop C4, per-caption assertions C6, parser
raster + positive control + oracle-log-only C7). The 648 dpi retry is not reachable on this fixture (both pages yield
boxes), so 648 dpi is reported as a side observation only.
