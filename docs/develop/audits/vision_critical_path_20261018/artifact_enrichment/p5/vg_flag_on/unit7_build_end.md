# Unit 7 evidence: TCM build end and §4 acceptance (2026-11-07 UTC)

## Result
- **Build:** "fork visual-graph build ended" `success` at 10:55:55. Row `retry_count` 0, `progress` 1, `built_through_ms`
  1793985944115 (= snapshot), `due_revision` 69da9b67…. Armed 17:25:44 on 11-06, so the run took 17 h 30 min.
- **Hold ≤ 1 h: PASS.** `forkindex_ragflow_18ae692a25c011f0b40b0242ac140007` in `monitor.tsv`: last absent sample
  09:58:54, first held 09:59:25, last held 10:55:40, first absent 10:56:12. That gives an upper bound of 57 min 18 s,
  with 107 contiguous held samples and one value (`26829dad-38bc-436c-b026-52b8983da5ae`) throughout.
  No ingestion task in the tenant during the window. The only `ingestion_task` rows updated after the 16:24 baseline
  are the throwaway parse (16:56-17:00) and three on dataset `33695765…` (FAILED/STOPPED 17:36-17:37 on 11-06, a
  dataset since deleted, not TCM's tenant). The second is unexplained lab activity during the build, outside the hold.
- **0 image encodes: PASS.** `docker logs -t jina-hf-runtime`, 2026-11-06T17:25:44Z to 2026-11-07T10:55:56Z (raw
  capture kept in the session scratchpad, 75 MB, 347,450 lines): 0 "Encoding images" and 340,166 "Encoding texts".
  There were 7,284 requests (5,284 `POST /embed`, 2,000 `POST /pooling`), all HTTP 200 and all from the lab egress
  172.18.0.16. First request 19:17:41, last 09:59:23 (before the write window). The container has been up since
  2026-10-29 with no restart in the window, and json-file logs have no rotation. So the request-free 17:25-19:17 span is
  real and not a coverage gap.
- **`vg1` by family: delta explained, accepted.**

  | | relation | entity | total |
  |---|---|---|---|
  | lab build 11-07 | 267,534 | 70,632 | 338,166 |
  | imported graph (prod at the 10-11 export) | 241,866 | 72,260 | 314,126 |
  | production now | 247,464 | 69,935 | 317,399 |

  Explanation, from per-document facets on `source_id` (vg1) and `doc_id` (`_vision` collection), lab vs production:
  - The lab's vision input is the 10-11 export, unchanged: 49,996 points, equal to the export manifest. Production
    has 49,354 now. Production's vision points changed after the export on 22 of 37 documents.
  - One document, `c804462f` (Chinese Materia Medica, pages 705-727), carries 17,534 of the +20,070 relations. The lab
    has 322 `region`/`caption` vision points there (about 15 per page) that production no longer has, and production
    has 12 `image` regions the lab lacks. Entities: +310 = 322 − 12. Figure-to-figure `adjacent` edges (same or next
    page) grow with the square of figures per page: 25,993 lab vs 9,152 production. The text side is identical
    (1,242 `txt` nodes).
  - The same pattern holds on the other large-delta documents (lab caption points / production caption points):
    `f177f224` 125/42, `16c0ee6c` 248/156, `d1364529` 181/134, `a55fc4cc` 71/0, `98f51b90` 53/33, `db153a21` 111/88.
    Production's `artifact_enrichment` runs on these documents (10-09..10-11) predate the export (production TCM idle
    since 04:00 UTC on 10-11; lab import 08:50). So the lab holds the post-enrichment state, and enrichment is not
    the difference. The caption units disappeared from production after the export: `c804462f`'s row was updated
    on 10-16 with no task row after 10-10. Which production step removed them (code or data repair) was not traced.
    The comparison does not depend on it.
  - The 15 documents with equal vision counts: entities equal on 12 and ±1 on 3. Relations differ by −0.5 % to +2 %.
    On `1ea7cf83` and `81f98549`, `adjacent` edges are identical (11,104 and 248). Every difference is a kNN similarity
    edge (`visually_similar`, `textually_similar`, `cross_modal_similar`), cross-document edges included. Those depend
    on the whole dataset's point set, which differs on the 22 changed documents.
  - Claim met: given the same per-document input, the build reproduces the structural edges exactly. The count deltas
    come from the lab's older vision input (pre-change captions), not from the build.
- **No late write after `verify 0`:** recorded gap (r1 F4). A success run never reaches the wipe; nothing new here.
- **Retrieval smoke: HTTP 200 PASS. VG neighbour expansion was not observable from `/retrieval`; a chat turn showed
  it on 11-07 (closed below).**
  - `POST /api/v1/retrieval` on TCM: "What are the functions of Huang Qin?" gave 200, code 0, 30 chunks in 7.3 s.
    "photo of dried Huang Qin root slices" gave 200, code 0, 30 chunks (25 image, 5 caption) in 3.6 s.
  - TCM's lab profile has `visual_graph_neighbor_k: 2`.
  - The response does not mark appended neighbours, and the api container logs no gateway line for `/retrieval`. The
    `vision_neighbours` admitted counter is logged only on the chat path (`internal/service/chat_fork_stream.go:73`).
  - Probe: three `visually_similar` edges in `967f553e` (A → B); query with A's caption text, `document_ids` that
    document, pages 1-2 of 100. A ranks first in all three. B's source chunk appears in two (ranks 19 and 51) and is
    absent in one. Whether B came from expansion or as a genuine hit cannot be told from the response. Recorded as a
    gap: expansion is not observable from `/retrieval` on this build. A chat turn (admitted counters) would show it.
  - The rebuilt graph does hold nodes for the hits. 28 of the first query's 30 hits are `txt:` nodes, with 126 edges
    touching them (production: 16 nodes).
  - **Closed 2026-11-07 12:54 UTC (P5 run 2 step 0), on binary `13059044`, without a paid call.** A throwaway dialog
    `b5step0tcmstub…01` was a row copy of the TCM dialog `7e44d1a3…`, changed only in `id`, `name`, `llm_id` and
    `tenant_llm_id` (the lab chat stub). Its `llm_setting` had `vision_grounding_enabled` false and the stub as
    `vision_grounding_id`, because the TCM dialog grounds with the OpenRouter qwen3-vl model. The question was
    `stomach_meridian_chart` from `../baseline/questions.jsonl`, sent with `stream: false`. The response was HTTP 200
    after 138 s. Retrieval completed (reference total 177). The answer step ended with the stub's `no active run`
    error, which is expected because no stub run was armed. The api's `fork answer turn` line had outcome `final`, 0
    refusals and admitted `vision_query` 2 and **`vision_neighbours` 2**. Those two are the by-id neighbour fetches
    of `_visual_graph_expand` (`vendor/rag/nlp/search.py:779`), which run only when `visually_similar` relations
    produce an expansion. The api log had 0 `byte drift|traceback|panic`. The dialog and its conversation were then
    deleted (0 rows remaining).
    - Caveat: the gateway also counts the answer path's group hydration under `vision_neighbours`
      (`internal/forkquery/gateway.go:229-231`). Before P5, TCM has no element groups, so this count is VG. After P5
      the same counter mixes the two.
    - Not shown: how many fetched neighbours survived the dedup and navigation filters and were appended. The answer
      worker's `visual_graph: appended` info line does not reach the api log.
- **Log scan: PASS.** `docker logs --since 2026-11-06T17:25:00Z` of the ingestor (kept since its 17:01 start) and the
  api: 0 `byte drift|traceback|panic`; `ingestor_capture.txt` 0. One `error` line each, both on dataset `33695765…`
  at 17:37 on 11-06: the ingestor's "range 0-12: canonical: canonical transport: invalid request" (the Go
  `ValidateRequest` refusal that `fix/u12-go-source-name` fixes) and the api's cancel of that run.

## Monitor
`monitor.tsv` ran from 17:00:57 on 11-06 without a gap, sampling every 30 s. It is stopped after unit 8's verify-0.
