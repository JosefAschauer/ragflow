# RC-389 T1 oracle re-run after R1 (2026-12-06)

Re-run of `p_parsers_20261202/oracle_t1/` (O1-O4 and the three bite checks) on the deployed lab after R1
(`69bbc96e3`, recreate 14:46Z; branch head `781b68c9d` during the runs). Design and claims: `DESIGN.md`; design
review: `review_sol_design_r1.md` (sol r1, SHIP WITH FIXES, all six taken). Runs 15:00Z-15:23Z (last stub summary 15:22:37Z), cleanup after.

## Verdict

**RC-389 is fixed on the deployed lab path, and the lab equals the fork oracle on O1-O3.** O4 is lab-only (as on
12-02); the bite checks differ by design.

| Claim | Result | Evidence |
|---|---|---|
| C1 lab = oracle (O1, O2, O3) | PASS | each: 3/3 points, 0 only_a/only_b, 0 payload mismatches, 9/9 vectors exact; equal stub request multisets (`r1o1k` `39a37aad…`, `r1o2` `842b8ea9…`, `r1o3` `55e7699c…`); per-caption chunks equal (`analysis.txt`). `collections.ok` is false only for `ragflow_doc_meta_<tenant>`, lab side, 0 points, created 2026-12-04 08:05Z by a later use of this tenant (qdrant log), not by these runs (qdrant-go log, not committed). `objects.ok` is false too: oracle 4, lab 0, because the lab MinIO was not read (a = oracle, b = lab, `scripts/cmp.sh`) |
| C2 deployed output corrected | PASS | beta-caption chunk `position_int` `[[2, 104, 520, 181, 420]]` on both sides; pre-R1 (12-02 `o1e`) `[[1, 104, 522, 1768, 2004], [2, 72, 379, 458, 469]]`. Alpha chunk `[[1, 104, 522, 184, 420]]`. Output change only; not attributed to one writer (lab and oracle run the same vendor) |
| C3 per-figure context (O1, O2) | PASS | raw bodies: the alpha prompt carries `alpha section` (and ALPHAMARK) and not `beta section`; the beta prompt carries `beta section` and not `alpha section`. Alpha chunk DESC-ALPHA, beta chunk DESC-BETA (O1, O2). Pre-R1 control: both 12-02 O1 prompts carried ALPHAMARK only |
| C4 beta crop | PASS | the beta-context request's image (`crops/post_r1_seq1_ctx-beta_img-beta-chart.jpg`, sha256 `c66460ef34ec…`) is the 5-bar orange beta chart; the same hash is in the oracle runs. Pre-R1 the beta figure's request sent a near-black crop holding only the caption "Figure 2. Beta chart …", no chart (`crops/pre_r1_seq1_ctx-alpha_img-black-crop-beta-caption.jpg`, `cc44015f…`), with alpha context; the alpha chart went once (`pre_r1_seq2_…`, `6d26b40a…`, the same bytes as post-R1). Lab MinIO objects not read |
| C5 O4 failure path | PASS | FAILED after 70.1 s, 6 requests (2 figures x 3 SDK attempts) all 500; task log: `Task failed: fork profile: range 0-2: Error code: 500 - {'error': {'message': 'chat stub: injected failure', 'type': 'stub'}}: canonical: canonical transport: processor failed: parser_failure` (identical to 12-02) |
| C6 bite checks | BITE | o1s, o2s: lab alpha chunk DESC-BETA, beta chunk DESC-ALPHA; o3s: both DESC-OTHER; each compare: the 2 figure points only_a/only_b, text point equal (3/3 vectors) |
| C7 RC-477 | PASS (no fire) | `c7/c7.out`: on the parser's raster (zoomin 3 = 216 dpi) both upright pages `sideways=False`; positive control: the same pages turned 90° fire (`True`) and come back upright. No `upright_sideways_raster` line in any oracle log (`r1o*/oracle_run.txt`; root INFO is configured at `harness/oracle_run.py:293` and the `pdf_parser` logger has no level or propagate override). The lab child discards stdout/stderr (`canonical.py:666-669`), so the lab side rests on lab = oracle text and positions |

## Deviations from the design

1. **Stub keys changed from the marker words to the section phrases.** The first O1 run (`r1o1/`, kept) used the
   12-02 keys ALPHAMARK/BETAMARK. Lab and oracle both FAILED identically (4 requests, 1 hit, 3 misses; equal
   multiset `06b0287e…`). The prompts show why: after the fix the beta figure's 32-token context is page-2 text
   (". The beta section explains the beta chart …"), but the window cuts the leading `BETAMARK.` word, so no rule
   matched. This was a fixture fit, not a defect. Every later run keys on `alpha section` / `beta section`, which each
   figure's own context contains and the other's does not. The swapped specs were reconstructed (the 12-02 lab specs
   were not stored).
2. Labels are `r1o*`, so the 12-02 stub transcripts (`t1-o*`) were not overwritten.
3. The tenant's model rows were re-bootstrapped (`t1-vlm` is now `ecb6d2a3…`). O1/O3/O4 resolve the image default by
   id, O2 by composite name with no `tenant_img2txt_id`.

## Side observation (RC-478 class, not this unit's claim)

On these fixture pages the same page turned 90° is detected as sideways at 216 dpi but **not at 648 dpi**
(`c7/c7.out`: `page1 dpi648 turned90 sideways=False`, same on page 2). That is the 216/648 split RC-478 describes, on
a real turned raster. The R1 pin found 216/648 agreement on the RC-417 fixture; this fixture shows the detector
itself can disagree. No parse path reaches it, though: by RC-478's corrected premise (2026-12-06) the 648 dpi
`__images__` retry fires only for an empty window (RC-130). So this is a detector-level fact, recorded under RC-478
for prod. No class change.

## Runtime facts

- Zero cost: the running ingestor's conf has `chat_model: stub` and `image_model: stub`; it is not attached to the
  cloud-chat network. Both bootstrapped instances had `base_url` `http://chat-stub:18090/v1`. Every request went
  to the stub (counts above).
- Preflight before each parse and oracle run: 0 RUNNING `ingestion_task`; open `task` rows only 31
  `artifact_enrichment` and 3 `visual_graph_due`.
- Logs 15:00Z-15:30Z (api, ingestor, admin; after the cleanup too): 0 `byte drift|traceback|panic`.

## Cleanup (verified)

- The 8 datasets were deleted through the API (`success_count 8`). The tenant's `knowledgebase` and `document` rows:
  0. Qdrant points: 0 in both of its collections.
- Instances and providers were dropped through the API: 0 providers, 0 instances, 0 of the 3 `tenant_model` rows.
- Defaults were reset to `''`/NULL. No `ragflow-go-oracle` container remains. All stub runs are ended.
- Not checked: the MinIO objects of the deleted datasets (no lab MinIO credential read; the API's dataset delete owns
  their removal), as on 12-02.
- **Left, as on 12-02:** the user `t1-oracle@lab.invalid`, its tenant, and its two empty collections.

Line citations in `review_sol_design_r1.md` are verbatim; the record review found two off by a few lines
(`landscape.py:167` is the INFO line, `pdf_parser.py:1894-1895` the raster and the call).

## Files

- `r1o*/`:
  - `compare.json`
  - `{lab,oracle}_text_points.json`
  - `stub_{lab,oracle}.{jsonl,summary.json}`
  - `oracle_seed.json`, `oracle_run.txt`
  - `analysis.txt`
  - Not every case has the full set: `r1o1` (FAILED, no export, no analysis) and `r1o4` (lab only, FAILED).
  - `lab_parse.out`
  - `r1o4/task_log_failure.txt`
- `crops/`: the decoded request images, before and after R1.
- `c7/`: the detector check and its output.
- `scripts/`: the 12-02 scripts repointed to this session's scratchpad, `runcase.sh` (defaults → lab → oracle) and
  `analyze.py`.
