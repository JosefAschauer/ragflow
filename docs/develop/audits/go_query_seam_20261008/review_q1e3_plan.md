# Review: Gate Q1-e3 plan (`q1e3_plan.md`), 2026-10-13

Scope: plan review at HEAD `8d5cdf1d3` (branch `spike/go-qdrant-rc1`). Read-only. I ran no docker command, no
driver phase, and nothing against the lab or production.
Checked against: `q1e_plan_v2.md`, `_v2_1`, `_v2_2`, `q1e2_plan_v2*.md`, `q1e2b_implementation_report.md` (fix
rounds 1-3, operator rulings), `q1e2b/` evidence, `vision_sidecar/harness/q1e_driver.py`, `q1e_common.py`,
`q1e_lab_window.py`, `q1e_prod_retrieval.py`, `internal/forkquery/route/{route.go,models.go}`,
`internal/forkquery/gateway.go`, `vision_sidecar/vendor/rag/utils/qdrant_conn.py`, `docker/compose.go-app.yml`.

Severity: blocker means the plan as written cannot run or cannot produce its report. Major means the conclusion
would be unsound or the run would fail predictably. Minor means a gap to close in the plan text.

Reviewers:
- codex gpt-6.1-sol (profile: default; `codex exec -s read-only`, exit 0, tree unchanged). 3 majors, verdict
  ACCEPT-WITH-FIXES. All three verified and merged into findings 1, 2 and 3 (Codex's #2, #1 and #3).
- In-model review of the same scope, which adds findings 4-17.

I checked every cited file:line before writing a finding.

## Findings

### 1. blocker: Runs. Per-block resumption and per-block phases are not possible with the committed store model
- **Problem.** The phase commands refuse a write store whose directory already exists:
  - `stores_absent` is at `q1e_driver.py:1303-1306`;
  - it is called by p2 (`:1408` `P.`/`R.<run>`), p3 (`:1597` `XL.`/`XP.`), p4 (`:1633` `T4L/T4M/T4P/T4H`) and
    probe-rerank (`:1701` `D.`);
  - `begin` also refuses an existing write-store case file (`q1e_common.py:183-184`).

  P1 has no label at all: `p1_modes` (`:545-547`) always writes `L.<run>`/`M.<run>`. `compare` reads only the
  unlabelled `L/P/XL/XP/T4*/R/M.<run>` (`:2375-2432`). Only `prod-rerun` takes a label (`:1363-1369`, `:1427-1460`),
  and only for the production side of P2 and P4.

  Two consequences:
  - Running the datasets as blocks (Psychology, music, TCM, then all three) in one window gives a second block's P2,
    P3, P4 or probe a refusal, because `P.<run>` and the other stores already exist.
  - "Re-run under a new store label" has no implementation for P1, P3, P4, probe or compare. `compare` cannot merge
    one case's evidence from several labels.

  The plan also contradicts itself: "one window, P1 → P2 → P3 → P4 → probe" over the whole matrix, and "each dataset
  block is resumable".
- **Fix.** Choose one model and write it into the plan:
  - (a) every phase over the whole matrix, with a failed phase re-run under a new run id (that is, a new window);
  - (b) a `--label` on p1/p2/p3/p4/probe-rerank/compare/acceptance/gate-c-vectors. Per-case store resolution in
    compare, gate-c-vectors and the acceptance layout (`dry_run_layout`, `:2657-2666`). Which label is
    authoritative for a case, recorded in `cases.json` or a block index.

  Add the chosen code to the mutant list.

### 2. blocker: Matrix, refusal row. An expected refusal fails P1 and aborts P3, and the expected lab answer is not pinned
- **Problem.** The phase machinery assumes every case is a successful retrieval:
  - `api_answer_check` requires HTTP 200, code 0 and at least one chunk (`:320-330`);
  - `p1_store_acceptance` requires `points/query`, `/embed` and `/pooling` in `L`/`M` (`:452-474`);
  - `cmd_p3` calls `sys.exit` on a missing `L.<run>/<k>` (`:1601-1603`), so the whole P3 stops;
  - P4 replays from `L`/`M` (`p4_modes`, `:1372-1379`), which a refused case never wrote;
  - compare's deviation row "legacy rerank_id refusal row" is the literal `"unexercised"` (`:2472`).

  The plan does not say which string is "production's verbatim `rerank_id`":
  - **`"98"`.** The production payload in every rerank-on case already sends `PROD_RERANK_REF = "98"` (`:92`,
    `:653`). The lab answers `RefuseLegacyModel` only if its DB holds a legacy `tenant_llm` row 98 of type rerank
    for the tenant (`models.go:255-275`). Otherwise `byID`, then `providerInstance`, then `byTypeAndName` end in
    a `LookupError` "Tenant Model with name 98 … not found" (`models.go:423-441`), surfaced through `inTry`
    (`route.go:530-532`). That is a data error, not a refusal.
  - **The dialog value `jinaai/jina-reranker-m0@default@VLLM`** (plan Facts table). `providerInstance`
    (`models.go:292-323`) falls back from the instance name `default` to the provider's only active instance. In
    the window, the VLLM provider's only instance may be `q1e-reranker` (window `db_change`). The model lookup by
    the pure name `jinaai/jina-reranker-m0` then misses the stored `jinaai/jina-reranker-m0___VLLM`
    (`RERANK_MODEL`, `:90`), and the outcome depends on the legacy rows.

  The lab answer is not pinned by any golden for either string.
- **Fix.**
  - Take the refusal row out of P1-P4 into its own cases file and step (lab API call plus production harness call,
    both recorded), with an `expected` field per case (`refused: RefuseLegacyModel` / `answers`).
  - Name the exact string.
  - Pin the expected lab answer from the code and the lab DB's row inventory (read-only SELECT before the window)
    or with a route golden.
  - Make compare read the row's result instead of the literal.

### 3. blocker: Report, deviation table. The F-Q-16, refusal, by-name and F-Q-4 rows are hard-coded, and F-Q-16 makes gate (d) fail by design
- **Problem.** compare's deviation list is literal for four rows:
  - F-Q-16 is `"status": "unexercised"`, with "TCM document_ids block deferred to Q1-e3" (`:2470-2471`);
  - the refusal row is literal (`:2472`), and so are by-name and F-Q-4 (`:2473-2474`).

  So "the deviation table (asserted rows exercised or not)" cannot be produced by the committed code.

  Beyond the table, gate (d) is affected:
  - the gateway forwards S25 upstream through `q1e-lab-proxy`, which records the raw answer;
  - only then does it drop other-document neighbours (`gateway.go:323-378`, `serveNeighbours` after `g.forward`);
  - so `L` holds the unfiltered S25 answer;
  - P4 replays `L` into the production harness, and the fork keeps the cross-document neighbours (F-Q-16);
  - the lab worker received the filtered answer.

  Gate (d), and `a_qdrant_p4` for any body built after S25, will then differ on every TCM `document_ids` case that
  has a cross-document neighbour. Today both are scored `failed` ("P4 is gated fully").
- **Fix.**
  - Specify the assertion: per TCM `document_ids` case, count the S25 points removed by the gateway (the lab
    response versus `L`'s S25 answer, or a gateway counter). The row is `asserted` only when the count is above 0
    and every (d)/(a-P4) difference traces to those ids. It is `unexercised` when the count is 0.
  - Add a rule that classifies these (d) rows as `asserted_deviation`, not `failed`.
  - Also record read-only that TCM's `visual_graph_enabled` is set, so that S24/S25 fire on this route
    (`route.go:599-635`).
  - Replace the literals with evaluated rows. Add the code to the mutant list.
  - Codex adds: S25 is fetched only when the expansion yields neighbour ids (`vendor/rag/nlp/search.py:677-685`). A
    restricted request alone therefore proves nothing; the assertion needs a recorded out-of-subset S25 neighbour.

### 4. major: Matrix. `cmd_cases`/`build_cases` are Psychology-only, and the plan does not specify the generator's fields
- **Problem.**
  - `build_cases` hardcodes `dataset_ids: [PSYCHOLOGY]`, `page: 1`, `page_size: 10`, `highlight: False` and ids
    `psy-q%d-r%d` (`:640-658`).
  - `cmd_cases` reads the managed gold file and the dialog of Psychology only (`:679`, `:685`, `:706-713`), and the
    heading read only for Psychology (`:696`).
  - The plan names a "case generator" mutant but never lists what it must emit:
    - per dataset, the dialog row;
    - `page_size` (the endpoint table maps `top_n` → `page_size`, so 8/20/8/50 instead of the dry run's 10 override);
    - `page` 2, `highlight` true, `document_ids`;
    - the three-dataset `dataset_ids`;
    - the TCM `7e44…` settings;
    - the override labels per case (`overrides` is a single Psychology-shaped dict at `:722-728`).

  The route and the harness both take these fields: `route.go:316-337` (`dataset_ids` list), `:370-377`
  (page/page_size, max 100), `:385-407` (`document_ids` must be owned by the datasets), `:491-504` (highlight). The
  harness passes the payload through (`{"op": "retrieve", "payload": …}`, `q1e_prod_retrieval.py` docstring).
  So expressibility is not the issue; the generator is.
- **Fix.** Add a field table per block: `dataset_ids`, `page`, `page_size`, `highlight`, `document_ids`, `top_k`,
  `similarity_threshold`, `vector_similarity_weight`, `rerank_candidates_count`, the lab `rerank_id`, the production
  `rerank_id`, and the source and override label of each value. The generator's output is then checked against that
  table by a test.

### 5. major: Matrix settings. `rerank_candidates_count`, the three-dataset settings and the production rerank ref are unspecified
- **`rerank_candidates_count`.** The route errors when `rerank_candidates_count < page × page_size`
  (`route.go:469-485`). `build_cases` always sends it (`:646`), so rerank-off cases are validated too. v2.2 V1 maps
  it verbatim from `dialog.rerank_candidates_count`, with any adjustment as an override. The plan's dialog table
  omits it for all four dialogs. Cases that may cross the limit:
  - `7e44…` with `page_size` 50;
  - Psychology page 2 at 20 × 2 = 40.

  If a dialog's value is below the window, both sides answer an argument error, and P1 acceptance fails.
- **The three-dataset block.** No production dialog covers all three datasets. The plan does not say whose `top_n`,
  `rerank_candidates_count` or reranker the 12 cases use.
- **The production rerank ref.**
  - The Facts table shows that the music and TCM dialogs carry `rerank_id = jinaai/jina-reranker-m0@default@VLLM`,
    a provider-instance form.
  - The committed generator sends production `"98"` (the legacy row).
  - "Settings from the dialog" and "mapped per the endpoint table" (v2: "production legacy ref 98 → …") disagree
    for these datasets.
  - Whether production resolves `…@default@VLLM` to the same config as row 98 (base URL, `llm_name`, `id` for
    usage) is not recorded.
- **Fix.**
  - Add `rerank_candidates_count` (and `meta_data_filter`, which `cmd_cases` refuses when non-empty, `:714-715`) per
    dialog to Facts.
  - State the three-dataset settings source.
  - Decide which production ref each rerank-on case sends. Record whether production's dialog ref resolves to the
    row-98 config, using a read-only SELECT of `tenant_model_instance`/`tenant_llm`.

### 6. major: Data gate 1 and gate (b). Excluding production-only ids is not implemented, and it is already known to trigger on TCM text
- **Problem.**
  - `gate_bc` compares the exact answers as `pa == pb` (`:2222-2227`). `text_dense` is a gate (b) stage
    (`STAGE_GATES`, `:1464`).
  - `q1e_plan.md:16` records 4 TCM text rows without `doc_id` added in production after the import. So TCM's text
    universe will be unequal, and the plan's fallback "exclude the production-only ids from per-leg equality" applies
    on its first run.
  - Nothing implements that fallback.
  - It is also not well defined for a top-`limit` exact answer. Removing the extra ids from production's list
    leaves it shorter than the lab's, and ids the lab ranks at the tail may have been pushed past the limit in
    production.
- **Fix.** Define the rule. Either:
  - add the same `must_not` (manifest ids or `is_empty doc_id`) to both sides' P3 stage bodies. These are
    driver-built, so both sides stay equal. Record the change as a stage transform like `exact=true`;
  - or compare the production answer after removal against the lab answer's prefix of equal length, and fail any
    lab id missing from production.

  Implement it with mutants. Otherwise state up front that TCM `text_dense` will fail, and say what F-Q entry it gets.

### 7. major: Gates. Gate (b) and (c) coverage is not predicted, and the structures are dataset-driven, not request-driven
- **Problem.**
  - Q1-e2b left `vision_pooled_*`, `vision_3stage_*`, `vision_maxsim_bare` and `vision_sparse_sibling` unexercised
    (`q1e2b_implementation_report.md:227-228`).
  - `qdrant_conn.py:693-743` chooses the structure from the dataset's vision expressions:
    - dense versus pooled prefetch (`prefetch_vector_name`);
    - the 3-stage cascade (`global_vector`);
    - the sparse sibling (`sparse_expr` inside the multivector query).
  - No request field in the matrix changes them.
  - The plan records neither music's nor TCM's vision settings. If they match Psychology's, the 83 cases leave the
    same six (b) structures and the sibling unexercised.
- **Fix.** Add a Fact, from a read-only SELECT of the three `knowledgebase.parser_config` vision blocks (or the
  export manifest's cached rows): the structures each dataset produces. State in the plan which (b)/(c) structures
  Q1-e3 can and cannot exercise, so that the report's "unexercised" is planned and not discovered.

### 8. major: Data gate 2. The SPLADE sha256 compares a directory with itself
- **Problem.**
  - The lab API/worker mounts `/home/jo/rf/ragflow_go/.runtime/vision/hf-cache` at `/lab-hf`
    (`docker/compose.go-app.yml:41`).
  - The production harness mounts the same `RUNTIME/hf-cache` at `/lab-hf` (`q1e_driver.py:1140`).
  - "sha256 of the SPLADE model files used by the lab worker and by the harness (the lab runtime hf cache on both)"
    is therefore equal by construction. The Q1-e2b report says so (`:361-362`, "both read the same `/lab-hf`
    cache").
  - The comparison that bears on lab-versus-production is against the model files that production's own server
    loads. Those encoded production's stored vision sparse vectors and are what production's live query path uses.
  - The v2 gate also named "token-sparse inputs", which the plan dropped.
- **Fix.** Hash the SPLADE snapshot that `VISION_SPARSE_MODEL` resolves to in `ragflow_test`'s HF cache, read-only
  through `docker exec … sha256sum` under `timeout`. Compare it with the lab cache. Hash the token-sparse inputs
  too, including the `rag/res` dictionaries mounted at `/lab-assets/rag/res` (`:1137`) against production's copies.
  Only an equal pair makes the harness's encodes a faithful stand-in for production.

### 9. major: Data gate 3. The G2 re-snapshot names no tool and no manifest path, and per-phase proof files collide
- **Problem.**
  - G2 is implemented inside the Go exporter (`internal/forkquery/labdata/export.go:394-640`, unexported
    `snapshot`/`compareSnapshots`, run through a manual test with production secrets). No harness command
    re-snapshots.
  - The manifest's location is not named. None is committed; the export writes it to `$X/manifest.json` outside
    the repository (`labdata_implementation_report.md:141`).
  - `cmd_proof` writes one `proof_before.json`/`proof_after.json` per rundir and never overwrites them
    (`:1854-1857`). "Before and after each phase" therefore needs a new labelled artifact.
  - The new code is missing from the acceptance's mutant list.
- **Fix.**
  - Name the manifest path and its sha256 (= `LAB_IMPORT_CONFIRM`).
  - Specify the re-snapshot as `q1e_prod_ro.sh` SELECTs of G2's fields, read-only: for the 91 ids, `run`,
    `progress`, `chunk_num` and `update_time`; dataset `update_time`; store counts; active tasks. Compare them with
    `manifest.snapshot_after`.
  - Write `snapshot_<phase>_{before,after}.json`, never overwritten.
  - Specify the universe count the same way: Qdrant `points/count` `exact` with `must_not` `match.any` of the 91 ids
    plus `is_empty doc_id`, run directly on production `127.0.0.1:6333` (as `gate-c-vectors` does) and on lab
    `qdrant-go` through the helper.
  - Add mutants.

### 10. major: Matrix, all three datasets. The multi-dataset preconditions are not established
- **Problem.**
  - The route refuses mixed embedding models (`embeddingAgreement`, `route.go:364-365`).
  - The fork silently drops the vision branch when the datasets disagree on `vision_retrieval_id`, sparse mode or
    sparse model (F-Q-4, `query_seam_map.md:322`).
  - The harness's model-host rewrite admits only `jina-hf-runtime:8080` and `jina-reranker-m0:8000`
    (`q1e_prod_retrieval.py:73`); any other `api_base` is refused and counted.
  - The plan does not record whether music, Psychology and TCM agree. If they disagree, the 12 three-dataset cases
    are either data errors or text-only answers (F-Q-4 exercised unknowingly). Meanwhile the plan says F-Q-4 is
    crossed "only where the Q1-d goldens already cover them".
- **Fix.** Add a Fact: each dataset's `embd_id`/`tenant_embd_id`, vision retrieval model, sparse mode and sparse
  model, plus each model's `api_base`, from a read-only SELECT. State whether the three-dataset block exercises F-Q-4.

### 11. major: Runs, time. The wall-time model is wrong, and the split rule is computed on it
- **Problem.**
  - "TCM ~10 s × 2 sides × 4 phases" counts 8 API requests per case. Only P1 (lab), P2 (production) and P4 (both
    sides) send API requests, which is 4.
  - P3 sends exact stage bodies, not requests. It runs in one helper container per case under `timeout 900`
    (`send_stages_lab`, `:1569-1575`) with a 300 s per-stage limit (`:1556`, `STAGE_CLIENT` `:862`).
  - The formula omits:
    - the cost of exact MaxSim on TCM, up to 49,996 points. A `vision_maxsim_bare` stage, if produced, has no
      prefetch and is brute force over every multivector;
    - two harness start-ups (P2 and P4, up to 900 s each, `:815`);
    - per-case control calls (begin and end through `docker exec`, per server);
    - one `docker run` helper per lab API call (`:345-353`);
    - the settles, `enter`/`leave` (the probes alone are budgeted at up to 5,400 s, `q1e_lab_window.py:52`), the
      proofs and `gate-c-vectors`.
  - The heading read scrolls every TCM text point with content in one helper under `timeout 600` (`:693-697`).
    Psychology was 16,119 points (`q1e2a/cases.json`); TCM's share of the 375,306 lab text points is far larger.
- **Fix.**
  - Base the estimate on the measured dry-run components (`q1e2b/r20261012t142057`: P1 3.5-4.4 s, P2 1.4-2.4 s, P3
    1.2-2.7 s per case, P4 0.3-1.4 s), scaled for TCM.
  - Time one exact TCM stage body read-only against lab `qdrant-go` before choosing one window or two.
  - Raise or chunk the P3 helper and heading-read timeouts for TCM.

### 12. major: Report. The plan has no pre-registered conclusion criteria
- **Problem.**
  - The acceptance requires completion, proof equality and `all_pass`, all of which are production-safety
    conditions. It sets no criterion on the gate results themselves.
  - With text drift (R4) and (c) recorded drift on every dataset, gate (a) on P2 will often hit the fix-round-3
    trade-off: "a shared id dropped because of a score difference fails" (compare `rulings.a`, `:2483-2488`).
    These failures are explained in advance, yet the plan sends "every unexplained failed row" to a new F-Q entry
    and has no rule for explained ones.
  - Without a rule fixed before P1, the run can "pass" with any number of failed rows, or invite rulings after the
    fact.
- **Fix.** Before P1, state what supports the claim "lab equals production on the endpoint". For example:
  - (a-P4), (a-encode), (b), (d) and the rerank transcripts are all `passed` or `asserted_deviation` on exercised
    rows;
  - (a-P2) `failed` rows are acceptable only when each differing id is shown to come from a (c) `recorded_drift` or
    R4 text-drift answer.

  Record how such rows are listed.

### 13. minor: Gates, rerank probe. It covers only the first two rerank-on cases, which are Psychology's
- **Problem.** `probe_picks` takes the first two rerank-on cases in case order (`:1653-1665`). With Psychology run
  first, the probe never sees music or TCM rerank bodies. TCM's carry the most page images. Yet "live rerank scores
  are drift unless the probe is clean" is applied to every dataset.
- **Fix.** One probe pick per dataset, and one from the three-dataset block. Give the cost in the time estimate.

### 14. minor: Evidence policy. It is consistent with the gates only if the stores are declared the evidence of record
- **Problem.**
  - The gates read the git-ignored stores, not committed files: `rerank_transcript` compares store keys
    (`:2278-2281`), `qdrant_bodies` reads `request` from the stores (`:1929-1932`), and probe determinism reads
    `D`/`M` (`:1734-1750`). So storing large rerank bodies as sha256 plus size in `q1e3/` loses no gate input.
  - It does make the committed evidence unable to re-derive (a)/(d) on its own.
  - "Large" has no threshold.
  - The hash is not named. It should be the store key (`qc.request_key`) plus the sha256 of the raw bytes, so that it
    can be matched against the store.
  - The 2 MB+ files were `probe_rerank/<k>/request.json`, written by `Phase.run` (`:405`), which is the code to
    change.
  - `compare.json` was 707 KB for 4 cases (`fix3/compare/compare.json`; drift 413 KB, gates 210 KB). At 83 cases,
    with TCM limits of 1024, it grows to roughly 15-30 MB, and the policy does not cover it.
- **Fix.**
  - Declare `.runtime/q1e/stores/*.<run>` the evidence of record, retained until the report review is closed.
  - Record a store-file sha256 index in `q1e3/`.
  - Define the threshold and the hash.
  - Decide whether `compare.json` is committed whole or with its per-id lists cut down.

### 15. minor: Runs, split windows. Aggregation is not specified
- **Problem.**
  - Two windows means two run ids, so two `compare.json`, two acceptance documents and two `gate-c-vectors` files.
    Each takes one `--run` (`:2615-2632`, `:2821-2851`).
  - The report rules do not say how per-gate counts and the "unexercised structures" lists combine.
  - The window writes its own evidence under `q1e2a/` (`q1e_lab_window.py:46`, `EVIDENCE`), not `q1e3/`.
- **Fix.** Specify aggregation: the union of rows, with "unexercised" meaning unexercised in both runs. Point the
  window evidence at `q1e3/`, or record the cross-reference.

### 16. minor: Matrix, questions. Feasibility of the heading rule and of the `document_ids` subsets is not checked
- **Problem.**
  - `heading_questions` takes one question per document (the first heading line with two or more words) in
    `doc_id` order (`:614-637`). Psychology needs 8 such documents and TCM 5.
  - The plan does not give the per-dataset document counts among the 91, or how many have a qualifying heading.
  - TCM's 5 heading questions are not de-duplicated against its 3 gold questions.
  - "The 2 manifest documents with the most chunks" is a strict subset only if a dataset has 3 or more manifest
    documents. Otherwise the `document_ids` cases equal the base cases.
  - `document_ids` page 1 with `top_n` 8 and threshold 0.2 must still return at least 1 chunk, or acceptance fails
    (`:328-329`).
- **Fix.**
  - Add per-dataset document counts and the number of qualifying headings to Facts.
  - De-duplicate across sources.
  - State a fallback if fewer than 8 or 5 questions qualify.

### 17. minor: Facts. The gate (c) expectation is reasoned from the text collection
- **Problem.** "So the text legs are drift (R4), and gate (c) on music and TCM is expected to be recorded drift" ties
  (c) to the text collection size. Gate (c) is the vision SPLADE leg, and the vision collections are equal in count.
  The Q1-e2b cause was per-collection segment/IDF statistics (`q1e2b_implementation_report.md:248-261`, 8 segments
  and 10,831 indexed vectors against 3 and 9,495).
- **Fix.** Record the read-only `GET /collections/<n>` segment and indexed-vector counts per vision collection on
  both sides as the basis for the (c) expectation.

## Verified clean
- **Case count.** 48 + 6 + 6 + 2 + 12 + 4 + 4 + 1 = 83.
- **Request fields exist on the lab route:** `dataset_ids`, `document_ids`, `page`, `page_size` (max 100),
  `top_k` (`knn_top_k`), `highlight`, `rerank_id`, `similarity_threshold`, `vector_similarity_weight`,
  `rerank_candidates_count`, `meta_data_filter` (`disabled` only) (`route.go:316-534`). The production harness
  passes the payload through.
- **Psychology rerank-on override.** The lab resolves the mapped instance ref against `kb.TenantID` (`route.go:530`).
  The Q1-e2b dry run already exercised it on Psychology, whose dialog has no reranker.
- **Gate (c) vector check at scale.** `gate_c_vector_rows` reads only the union of both exact top-k answers per (c)
  stage (`:2570-2612`), not the collection. It is keyed per (case, stage, collection), which also works for
  three-dataset cases.
- **Idle check.** It runs before every phase (`cmd_p1/p2/p3/p4/probe-rerank`, `cmd_proof`, `gate-c-vectors`).
- **Concurrency 1.** `Phase.run` sends one request at a time.

## Codex disposition
| Codex | here | verified against |
|---|---|---|
| #1 refusal row has no execution contract (major) | finding 2 (raised to blocker: P3 `sys.exit` at `:1601-1603` stops the whole phase) | driver `:320-330`, `:452-474`; `route.go:525-534` |
| #2 resumable blocks lack store selection (major) | finding 1 (blocker: a second block's P2 is refused) | driver `:1408`, `:1597`, `:1633`, `:1427-1459`, `:2371-2382` |
| #3 deviation rows hard-coded; F-Q-16 needs a real cross-document neighbour (major) | finding 3 (blocker: gate (d) fails by design without a rule) | driver `:2470-2474`; `search.py:677-685`; `gateway.go:355-371` |

Codex's verdict was ACCEPT-WITH-FIXES. I disagree on the verdict for three reasons:
- the three items above stop the run (findings 1 and 2) or the report (finding 3) unless the driver is changed;
- findings 6, 8 and 9 show that two of the three data gates are vacuous or unimplemented;
- finding 12 shows that the plan defines no criterion that turns gate results into a conclusion.

## Verdict
**REWORK.**

Findings 1-3 need specified driver work before the matrix can run or the report can be produced:
- block/attempt labels and per-case store selection;
- a separate refusal-row contract;
- evaluated deviation rows with an F-Q-16 assertion rule.

Findings 4-12 need new Facts and rules in the plan text:
- the generator field table;
- `rerank_candidates_count` and the three-dataset settings;
- the production rerank ref;
- the exclusion rule for unequal universes;
- the predicted (b)/(c) structures;
- a SPLADE hash against production's own cache;
- a named G2 tool and manifest path;
- the multi-dataset preconditions;
- a measured time model;
- pre-registered conclusion criteria.

Findings 13-17 are text fixes.
