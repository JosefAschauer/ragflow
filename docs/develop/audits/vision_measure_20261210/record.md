# M1 record: harness and query freeze (2026-12-10)

This is unit M1 of `design.md` r2. Its result: **the preflight passed** (`res/preflight.json`), so the unit's stop
condition did not fire. The lab app, `vision_sidecar/` and the Go code are unchanged.
- Writes went only to this directory.
- Lab reads: qdrant-go (GET and read POSTs only), the encoder, `/retrieval` as the owner, and SELECTs on MySQL.
- The prod read was one `cat` of the label file.

## Freeze

The freeze commit is `2068594e40`. It came before any Q-F run beyond the R-a spike, whose pilots were captured
questions cap-01 and cap-03.

| file | content |
|---|---|
| `inputs/queries_captured.json` | 16 captured questions in lab datasets (Q-F); 14 of them have page gold (Q-C). Exclusions are counted in the file |
| `inputs/queries_tcm_eval.json` | 7 TCM eval questions (Q-F) and the 2 tcm-007 anchors |
| `inputs/queries_lead_{psychology,music,tcm}.json` | 20 questions per dataset. The lead wrote them from a seeded page sample (`sample_pages.py`, seed 20261210, 40 page points drawn per dataset), one per usable page, taking the first 20 usable pages in draw order; skipped pages and their reasons are listed. Music questions are in German, the language its users ask in, against mostly Russian pages. Each question's source page was re-checked as an existing page point |
| `inputs/kb_rows.json`, `inputs/documents.json` | The lab kb rows (`fork_dataset_profile.parser_config`, `vision_generation` 0) and the 91 documents |

- **Census correction:** design r2 says 17 questions (14 music) and 12 cited doc_ids. The same 133-row file gives
  **16 questions (13 music, 3 TCM) and 15 doc_ids**.
  - All other census numbers hold: 133 rows, 118 `correct`, 15 `wrong`, 107 with a page, 55 with a region.
  - Every `wrong` question also has `correct` rows.
  - The two "Abstimmung auf den Klang" questions differ in text and stay two questions.
  - One cited doc (`77c108b5…`) has a longer stored name in the lab. The id and dataset match, which is what the
    design states.
  - No design rule depends on these counts. They change only the denominators.

## How the harness is built (deviations from design r2, all on the read-only side)

- **Container** (`run_harness.sh`):
  - It uses `--volumes-from ragflow-go-app-api-1:ro` rather than plain `--volumes-from`. The api's writable
    eval-store bind is read-only here.
  - It joins the networks `qdrant-go-private` and `model-egress` and keeps the x-app hardening: `0:1000`, cap-drop
    ALL, read-only root, tmpfs `/tmp`, 6 GiB.
  - The audit directory is read-only except `res/`.
  - The owner's token is copied to a private 0640 file for the run: uid 0 has no capabilities, so the original
    0600 file is unreadable.
- **Vendored modules:**
  - `canonical_bootstrap.load_query_modules()` loads them unchanged, ORM deny included. The deny caught
    `model_instance`'s connection context on the first try, which shows the deny is live.
  - The harness reproduces `isolate("query")`'s environment and inert config (`canonical_bootstrap.py:333-357`),
    but not its sandbox. That sandbox's audit hook would also refuse the harness's own reads.
- **Encoder:**
  - `TenantLLMService.model_instance` builds it, after the worker's own `install_model_construction` adapter, with
    usage accounting denied, from the config Go builds (`models.go:150-192`; the tenant_model row
    `2c388462…`: HuggingFace, `http://model-egress:18080`, max_tokens 4096, no profile).
  - The key is `canonical_index.model_key()`, which is empty in the lab. It is the remote runtime.
- **Qdrant:** reached directly at `qdrant-go:6333`, which resolves to `172.20.0.2`. The httpx transport admits GETs
  and the POSTs `/points`, `/points/query`, `/points/scroll` and `/points/count`, and refuses everything else.
  `refused_requests` is empty.
- **R-a substitutions**, as design r2 lists them:
  - the encoder double, called once per question, which returns the stored `.npy`;
  - direct Qdrant;
  - `get_vision_generations` from the frozen kb rows;
  - `sparse_model=None`;
  - and, not listed in r2, the model-construction adapter above. That adapter applies to the harness encoder
    only; R-a uses the double.
- **Variants:**
  - One raw `query_points` builder serves (a), (b), (c) and stage 1.
  - Its filter equals the vendored `_build_filter` output for the same condition (gate `filter_equals_vendored`).
  - (b) puts the filter on the prefetch only.
  - Hit ids are the vendored store's: the payload's `id`, then the point id (`qdrant_conn.py:191-195`). The first
    spike run differed on exactly this.
- **Page-base control:** the label's region `img_id` does not exist in the lab, which re-ingested the document. The
  control therefore reads Bensky (`69f1d25c…`) pages 1109-1111 by (doc, page):
  - only page 1110 carries the captured answer's evidence ("opens the nasal passages");
  - no point has `position_int[0][0]` ≠ `page_num_int`;
  - on every pilot, each fused vision chunk's `page_num` is among its `positions` pages.

## Preflight (`res/preflight.json`, design r2 M1 list)

| item | result |
|---|---|
| qdrant-go reachable, collections re-listed | the three per-KB generation-0 collections; no legacy tenant-wide one |
| encoder answers through the model object | 12×128 for cap-01 in 0.16 s |
| encoding deterministic | byte-identical across two calls; every embedding is stored anyway (`res/emb/`) |
| relation rows | 0 (`knowledge_graph_kwd=relation`, `visual_graph_kwd=vg1`) |
| `mom_id` | 0 in text and vision for all three datasets; positive controls 387,035 / 16,119 / 3,352 |
| `page_sparse` loads | **unknown**: no `page_sparse` chunk in any pilot answer (see below) |
| R-a constructs | yes, with no `vision_sidecar/` edit |
| `/retrieval` as the owner, non-empty | 20 chunks for each dataset |
| `source_branch` and `positions` kept | yes |
| R-a = (b) direct, key for key and in order | TCM cap-01, music cap-02, Psychology lead-psy-01: 20 of 20, 0 dropped by the re-check; R-a logged no warnings (the TCM neighbour expansion ran and found nothing) |
| R-b | pass on all three: each fused answer has 20 vision chunks, every one in (b)'s list |
| (c) TCM timing | 5.4 s (8.8 s in the spike); the bound is 300 s server-side plus the client timeout |

## Facts for M2 and M3

- **Fused@20 is the vision list on these pilots.** Every chunk of all three pilot answers has `source_branch`
  `vision`.
  - This follows from the RRF arithmetic (`search.py:1413-1444`). The weights are text, sparse, vision =
    `0.25,0.10,0.65` and each branch adds weight/(60+rank).
    - Vision rank 20 scores 0.65/80 ≈ 0.0081.
    - A key without a vision candidate reaches at most 0.25/61 + 0.10/61 ≈ 0.0057.
  - With `vision_topk` 20 and `page_size` 20, the first page of E-a is therefore **the set of the 20 vision
    candidates**. Text or sparse merges on the same key (`vision+text`) can only reorder them.
  - M3 must report the fused C3 number with this fact. It is close to (b) by construction, not by measurement.
- **`page_sparse` stays "unknown"**, for the same arithmetic reason. It cannot reach the first page, so its absence
  proves nothing (r2 review F3).
- R-b is consistent with this and adds little: it is a pass on a list that equals (b).

## Review (codex-code-reviewer, TIER regular, `review_m1_harness_sol.md`)

Codex returned REVISE, with its F1 graded a blocker. The Claude re-grade returned **ACCEPT WITH FIXES**, and the lead
checked each finding against the code.

- **Folded and verified:**
  - **#1:** `summarize` marks TCM C1/C2 (both fidelities and stage-1 survival) "unavailable" when any TCM (c) call
    failed (design r2 Variants (c), F6). Check: a scratch copy of the smoke rows with an injected TCM (c) error.
    TCM shows "unavailable" and excludes the question; music is unchanged.
  - **#2:** R-b now checks against the post-dedup (b) list.
  - **#3:** the re-check mirrors the vendored `_matches_condition` rules: `float()` of `available_int`, missing
    counts as available, IsEmpty means missing/None/[], and list membership for `vision_context_only_b`.
  - **#6:** a new gate, `readonly_transport_installed`. A PATCH on a non-existent collection must be refused
    in-process and must appear in the refused list.
  - After these fixes the preflight was re-run: **PASS** on every gate, including the new one.
- **Accepted as NITs:**
  - **#4:** a tie at rank 20 is broken among 21 points by hit id. Ties are flagged (`tie_at_cutoff`), and the smoke
    shows none.
  - **#5:** a subset `--pilot` run is not the recorded preflight.
  - **#7:** `filter_equals_vendored` proves `_build_filter` applied to the hand-copied lane condition. The R-a list
    match covers what the lane actually sends.
