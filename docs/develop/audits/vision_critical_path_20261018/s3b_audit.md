# S3b audit: the answer path's Qdrant and object reads against the gateway grammar (2026-10-24)

Revision r1 (enumeration only, no code; review r1 `review_s3b_audit_r1.md` ACCEPT WITH CHANGES, findings 1-5 verified and taken, plus the advisor's A1c, `/documents/exists` and production-object checks). Route: this audit → codex-code-reviewer TIER complex → design for the
grammar changes → implement → review (cap 2) → deploy and re-run S33 (`handover_s3b_answer_shapes.md`).
Shape ids S1-S28 are gateway shapes (`internal/forkquery/shapes.go:45-60`, `q1a/inventory.md`, `w2c_audit.md`).
New families found here are named **A1-A6** (answer-only); they are labels for the design, not admitted shapes.

## 0. Hard facts (verified 2026-10-24 in this session)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` at `3234e5d22`. The lab api runs the W2d
  binary (started 14:27:33). `ingestion_task`: COMPLETED 112 / FAILED 8 / STOPPED 2, none RUNNING (checked before
  each run). Nothing under `vision_sidecar/` was changed; `git status vision_sidecar` stays clean.
- **Who registers delegations:** query mode (`internal/forkquery/route/route.go:615`) and answer mode
  (`internal/service/chat_fork.go:180`). Both share one grammar (`shapes.go`) and one gateway; an admission added
  for answer mode is also reachable by query-mode workers (which do not send these shapes: their readers are
  `chunk_api.py:531-597` only, `w2c_audit.md` §0).
- **Answer-mode delegation:** `Documents: nil` always (`chat_fork.go:178-181`, `w2d_design.md` §3.1), so
  `docRequiredWhenRestricted`, `RefusalDocScope` and the doc half of `checkPoints(documents=true)` are moot for
  every row below; `Vision`/`VisualGraph` come from `route.DelegationFlags` (TCM: vision on, visual graph on;
  music and Psychology: vision on, visual graph off).
- **Features Go refuses before any read** (`forkRefusals`, `chat_fork.go:286-359`): `use_kg`, `keyword`,
  `cross_languages`, `toc_enhance`, `reasoning` (body or dialog), `tts`, SQL retrieval (`field_map`), `tag_kb_ids`,
  web search, attachments, `llm_id` override, vision rerank, `meta_data_filter` auto/semi_auto. Readers behind
  them are listed in §2 as "Go-refused" and need no grammar change now (they come back when the feature does).
- **`GatewayRefused` is a `BaseException`** (`canonical_query.py:64-69`), raised by the worker's transport on any
  403 with `X-Lab-Refusal` (`canonical_query.py:411-425`), Qdrant and `/objects/get` alike. The vendored tree has
  **no bare `except:`**, and its `except BaseException` handlers are off the answer path or re-raise
  (`artifact_gold_service.py:160` and `abstain_eval_service.py:136` clean up a temp file and re-raise;
  `common/mcp_tool_call_conn.py` is MCP tooling, not imported by the chat path; `vision_retrieval_model.py:1025` re-raises; review r1 found the list incomplete but the conclusion holds): every swallow site the answer path
  reaches is `except Exception`, so any refusal ends the turn. `thread_pool_exec` forwards `BaseException` to the awaiting
  caller (`common/misc_utils.py:245-260`).
- **Recording method** (handover step 1, option 2): the W2a step-0 harness, unchanged except that its stand-in
  keeps every Qdrant request body (`s3b/record_answer_shapes.py`, diff = the body line plus `S3B_DIALOG` /
  `S3B_CHAT_INSTANCE` env overrides), bound over `/sidecar/harness/w2a_step0.py` by `s3b/compose.record.yml`
  (otherwise `docker/compose.w2a-step0.yml`: free by topology, stub chat, real qdrant-go, lab MinIO, SELECT-only DB
  user). The stand-in forwards every read (`q1e_qdrant_proxy.classify`), so **readers behind a would-be refusal
  run too**: the recording is not cut at the first refusal as S33 was.
  - TCM: `w2a/cases.json` (11 stream + 2 non-stream turns), 13/13 PASS, 2,246 Qdrant requests, 2,319 object reads
    (`s3b/out/tcm/`).
  - music: dialog `4fd968f6…` (the S33 throwaway), synthetic cases `s3b/music_cases.json` (2 stream + 1
    non-stream), 112 Qdrant requests (`s3b/out/music/`). Harness verdict FAIL for reasons outside this audit: each
    turn answers the dialog's `empty_response` (finding F5) and the rerank control fails (the dialog has no
    reranker).
- **Classification method:** `s3b/zz_s3b_classify_test.go` replays every recorded request through the gateway's
  own checks in `serveQdrant`'s order (route switch, collection kind, doc-meta routes, `PUT /index`, query string,
  `checkQuery` / `checkScroll` on the first page with `offset` stripped / `checkNeighbourFetch` / `checkRetrieve`)
  against a delegation built by `Registry.build` with the dialog's real tenant and dataset ids
  (`s3b/classify/scope_*.json`). Run by `s3b/classify.sh` (the package copied with the test added, overlaid
  read-only in `docker/go-lab-test.sh`, `GO_LAB_BUILD=build-rc2`). **Positive control:** the three S33 bodies
  (`w2d/s33_text_scrolls.json`) classify as S21, S21, `filter` — the live turn log's `text_scroll 2` then
  `refusals ["filter"]`. Families: `s3b/families.py` (clause key, match kind and value type, `is_empty` set,
  `must_not`, envelope; values ignored). Answer-side checks (`checkPoints`) are not replayed (the stand-in does not
  keep responses). The filtered scroll and query families carry a delegated `kb_id` clause, so their answers pass
  the kb check by construction; the by-id reads (S17, S25, S26, A4, A6; A6 also reads the legacy tenant-wide
  `ragflow_<tenant>_vision`) have no `kb_id` clause, and their
  answers are exactly what `checkPoints` guards (unverified by this recording).
- **Lab data probes** (read-only, `qdrant-go`; one production read, `qdrant`): no vision point of TCM, music or
  Psychology carries `image_width > 0` (lab: 0/0/0; production TCM: 0); no lab point carries
  `artifact_group_kind` (vision) or `artifact_group_region_ids` (text).

## 1. Impact checked (CodeGraph callers, this session)

| Symbol (a design would touch) | Callers | Note |
|---|---|---|
| `checkScroll` (`shapes.go:737`) | `serveScroll` (`gateway.go:419`); test `shapeOf` (`gateway_test.go:501`) | A1/A2 land here; key switch at `:762-781` falls to `documentScrollLeaf` today |
| `checkFilter` (`shapes.go:281`) | `checkHybrid`, `checkDenseOnly`, `checkMaxSim`, `checkVisionSparse`, `checkScroll` | shared by every query and scroll shape: a change here reaches S2-S23 |
| `parseFilter` (`shapes.go:249`) | `checkFilter`, `checkVisualGraphFilter` | reads only `match.any` and `is_empty`; scalar `match.value` → `RefusalFilter` |
| `stringList` (`shapes.go:393`) | `checkScopeValues`, `checkMetaFilter`, `checkVisualGraphFilter` | strings only; `page_num_int` values are ints |
| `matchValueClause` (`shapes.go:436`) | `checkMetaFilter` only | the one existing value-clause reader (doc-meta) |
| `readEnvelope` (`shapes.go:202`) | the four query checkers, `checkScroll` | `with_vector` must be `false` (A4 sends a list) |
| `checkNeighbourFetch` (`shapes.go:869`) | `serveQdrant` (`gateway.go:213-222`, only when `VisualGraph`) | A3, A6 |
| `checkPoints` (`shapes.go:915`) | `serveChecked`, `serveNeighbours` | answers of A1/A2 carry `doc_id` and `kb_id` |
| `restartChain` (`gateway.go:532`) | `serveScroll` | A1's re-query repeats its first page (§3) |
| `serveObject` (`gateway.go:691`) | `ServeHTTP` (`gateway.go:110`) | A5 |
| delegation registrations | `route.go:615` (query), `chat_fork.go:180` (answer) | any admission reaches both modes (§0) |

## 2. Every Qdrant reader on the answer path

Explorer sweep (`s3b/static_readers_explorer.md`, file:line evidence per row) reconciled with the recordings.
Rec = recorded (TCM / music request counts). Verdict = today's gateway answer.

| # | Reader (vendored) | Gate | Wire request | Rec | Verdict |
|---|---|---|---|---|---|
| R1 | `Dealer.retrieval` → `search` text hybrid/dense (`search.py:2540`, `:1537-1565`); callers `dialog_service.py:1546, 1581, 1617, 1838` | every turn with knowledge | S2/S10/S13/S15, S14; `PUT /index` S1; `GET` info/exists | 13 / 3 | admitted |
| R2 | zero-hit retry (`search.py:1566-1586`) | `total == 0` | S16 (with `doc_id`) or R1 again | 0 / 0 | admitted (query-mode shape) |
| R3 | vision multivector (`search.py:486-550`) | vision KB | S19 / S23 | 13 / 3 | admitted |
| R4 | vision sparse (`search.py:~560-580`) | sparse model | S20 | 13 / 3 | admitted |
| R5 | `_expand_visual_neighbors` (`search.py:618-708`) | `visual_graph_enabled`, candidates | S24 scroll + S25 `POST /points` | 26+11 / 0 | admitted |
| R6 | `_ground_page_candidates` → `retrieve_vision_vectors` (`search.py:791-840`, `qdrant_conn.py:1203-1221`) | grounding on (TCM: `vision_grounding_enabled` true) **and** page candidates with `image_width`/`image_height` > 0 | `POST …_vision/points` `{"ids":[…],"with_payload":true,"with_vector":["vision_late"]}` | 0 / 0 (no point has the fields, §0) | **A4: refused** (`RefusalRoute` without visual graph; `RefusalWithVector` with it). `except Exception` at `:839` does not catch it |
| R7 | `_fetch_text_chunks_by_ids` (`search.py:884-902`) | vision hits' source chunks | S21 | in 52 / 6 | admitted |
| R8 | `annotate_group_displays` (`search.py:1055-1131`) | group chunks | S18 / S22 | 0 / 0 (no group data) | admitted |
| R9 | `retrieval_by_toc` (`search.py:2863-2930`) | `toc_enhance` | `doc_id` scalar + `toc_kwd` | — | Go-refused (`RefuseTocEnhance`) |
| R10 | `get` by id (`retrieval_by_children` `search.py:2953`) | `mom_id` chunks | S17 | 0 / 0 | admitted |
| R11 | `_hydrate_chunk_vectors` → `fetch_chunk_vectors` (`dialog_service.py:226-265` ← `:3351`, behind `elif embd_mdl and not answer_self_cited` at `:3348`; `search.py:1773-1800`) | a chunk whose `vector` is non-empty. On Qdrant none is: ranked chunks carry `vector: []` (`retrieval_vector_field` None, `search.py:1477`; every main read sends `with_vector false`), and `retrieval_by_children` builds the parent with `vector: []`, copying only a child `*_vec` key (`search.py:2978-2986`), which ranked chunks do not have; so `dim` stays 0 and the helper returns at `dialog_service.py:239-245` (review r1 F1) | if reached: scroll text `{"filter":{"must":[id any, kb_id any]}, "with_vector":["dense","sparse",<text_lexical>], limit 256}` (`qdrant_conn.py:759-777`; no `available_int` clause) | 0 / 0 | **A4b: refused** if reached (`RefusalWithVector`; no `must_not` for `hydrationLeaf`); **unreachable on the Qdrant answer path by code**. Would escape `except Exception` at `:262` |
| R12 | section routing → `PageChunks.prefetch` (`section_evidence.py:71-100` ← `:239` ← `:184`/`:256` ← `dialog_service.py:1743`; also the lazy `PageChunks.get` → `prefetch([page])` at `:107-111` for any later page the walk needs, a one-page A1) | numbered-section references | **A1** | see R13 | **refused** (`filter`) |
| R13 | section page groups → `_prefetch_segment_pages` → `PageChunks.prefetch` (`section_evidence.py:304`, `:397-420` ← `dialog_service.py:1957`) | selection mode not catalog and a selected chunk from an outlined document | **A1** (first page) and **A1c** (continuation) | 661+50 / 28 | **refused** (`filter`) — every recorded turn |
| R14 | continuation pull-in (`vision_pipeline.py:4268-4294` ← `:4237` ← `dialog_service.py:1947`) | a selected chunk ending mid-structure | **A2** | 112 / 0 | **refused** (`filter`) — every recorded TCM turn |
| R15 | `_fetch_source_chunk_fields` (`vision_pipeline.py:2854-2887`; callers `dialog_service.py:2264, 2275, 2572, 1998, 1732`) | locator text, prompt images, section clusters | S21 | in 52 / 6 | admitted |
| R16 | `_hydrate_group_members` → `get_points_payloads` (`vision_pipeline.py:2889-2941` ← `dialog_service.py:1972`) | GROUP chunks with `artifact_group_region_ids` | `POST …_vision/points` `{"ids":[…],"with_payload":true,"with_vector":false}` per vision collection | 0 / 0 (no group data) | **A6: admitted as S25 only with the visual graph; `RefusalRoute` without it** (music, Psychology) |
| R17 | doc-meta (`w2c_audit.md` §2): S26 via `generator.py:691` and `section_evidence.py:149`; S27 via `vision_pipeline.py:149` and `dialog_service.py:1289`; S28 via `dialog_service.py:1684` | as W2c | S26 / S27 / S28 | 328 / 5+3+3 | admitted |
| R18 | text-lexical branch (`search.py:~1500-1515`) | no embedding model | lexical query + `GET` info | 0 / 0 | query-mode shape (QP) |
| R19 | SQL retrieval (`qdrant_conn.sql`) | `field_map` | none (raises) | — | Go-refused |
| R20 | agentic/reasoning (`agentic_rag.py:655, 778`, harness tools) | `reasoning` | includes `chunk_list` `doc_id` scalar | — | Go-refused (`RefuseReasoning`) |
| R21 | KG retrieval | `use_kg` | none (`kg_retriever` is None) | — | Go-refused (`RefuseUseKG`) |
| R22 | tag readers: `label_question` (`rag/app/tag.py:123-143`) as an argument of every `retriever.retrieval` call (`dialog_service.py:1562, 1597, 1633, 1858`) → `all_tags_in_portion` / `tag_query` (`search.py:2825-2860`) | a KB with `tag_kb_ids` | tag aggregation reads | — | Go-refused (`RefuseTagKBs`, `chat_fork.go:344`) |
| W1 | `_ensure_text_indexes` `PUT /index` (`qdrant_conn.py:833-846`) | every hybrid search | S1 | 13 / 3 | admitted (`answerIndex`) |
| W2 | `_ensure_sparse_schema` (`qdrant_conn.py:822-831`) | collection without the sparse vector | `PUT` collection | 0 / 0 | `RefusalRoute` (a write; correct to refuse) |

Reconciliation: every recorded family has a static owner (§3); every static row not recorded is explained by a
named gate (data absent in lab and production TCM, or a Go refusal). No orphan in either direction. Not covered by
a recording: the music path after `kb_prompt` (F5), Psychology (no dialog in the lab; same dataset flags as music:
no `symbol_domain`, vision on, visual graph off — "same path by code, unrecorded"), follow-up turns on music.

## 3. Recorded shape families and today's verdict

All on the text collection `ragflow_<tenant>`, `POST /points/scroll`, `limit 256`, `with_payload true`,
`with_vector false`, delegated `kb_id` as `match.any` (one value here; the fork appends every request dataset).

| Family | Filter | Counts (TCM / music) | Owner | Refusal today | Classification labels for the design |
|---|---|---|---|---|---|
| **A1** | must: `doc_id` **match.value** str, `page_num_int` match.any **[int]** (1-302 values recorded), `is_empty` `artifact_group_kind`, `compile_kwd`, `navigation_kind_kwd`, `kb_id` any; must_not `available_int < 1` | 661 / 28, all 13 + 3 turns | R12/R13 `PageChunks.prefetch` first query | `filter` (`parseFilter`: scalar clause) | new leaf; value-clause reader for `doc_id`; int-list validation for `page_num_int` |
| **A1c** | A1 plus `offset` (str point id) | 50 / 0, 20 chains in 11 turns | any A1 search whose filtered set exceeds one wire page: `_iter_scroll_points` (`qdrant_conn.py:759-787`) drains the chain until `next_page_offset` is null whatever the caller's `limit` (sliced in memory), so the **first** `PageChunks` query already sends every continuation page, and the `limit=total` re-query repeats the whole chain | `filter` (first page refused, so the chain never starts) | continuation of A1. Observed sequence (store log `seq`): every chain is `F C… F C…` (15 × `FCFC`, 5 × `FCCFCC`), pages contiguous, only one `GET /exists` between the drained first chain and the re-query's first page; so `restartChain` restarts a chain with no pending offset (nothing in flight is cancelled; W2c N2 not triggered here) |
| **A2** | must: `doc_id` **match.value** str, `page_num_int` **match.value int**, `is_empty` `navigation_kind_kwd`, `kb_id` any; must_not `available_int < 1` | 112 / 0, all 13 TCM turns | R14 continuation pull-in (`limit 4` sliced in memory; the wire page is 256). Music 0: `dialog_service.py:1947` runs before `kb_prompt`, but the selected empty-content region chunks never satisfy `chunk_ends_mid_structure` (a gate, not a cut-short turn) | `filter` | new leaf; value-clause reader for `doc_id` and an int `page_num_int` |
| A4 | `POST …_vision/points` ids, `with_vector ["vision_late"]` | 0 / 0 | R6 | `RefusalRoute` / `RefusalWithVector` | data-gated; decide admit (fork feature, operator rule) or record as an open refusal |
| A4b | text scroll ids + kb_id, `with_vector` list, no `must_not` | 0 / 0 | R11 | `RefusalWithVector` | unreachable on Qdrant by code (R11); record, no admission needed unless the code path changes |
| A6 | `POST …_vision/points` ids, `with_vector false` on a delegation without the visual graph | 0 / 0 | R16 | `RefusalRoute` | data-gated (group chunks); the vision by-id route is keyed on `VisualGraph`, not on the reader |

Admitted families (unchanged): S1, S2/S10/S13/S15, S19, S20, S21, S24 (from and to), S25, S26, S27, `exists`,
`info` (`s3b/classify/families_*.txt` lists each with counts and an example seq).

Value-level facts the design needs (recorded): A1's `doc_id` is one of the request's documents only through the
selected chunks (answer scope nil); A1 and A2 read every tenant's text collection with all request `kb_id`s
(`index_name(tid) for tid in tenant_ids`), like S16; `page_num_int` values are non-negative ints (JSON numbers
without a fraction).

## 4. Object reads (`GET /objects/get`)

- Readers (static): rerank image loads `search.py:723-725`, `:2068-2085` (query path too); multimodal final
  answer image loads `vision_pipeline.py:5429`, `:5955`. Recorded: TCM 2,319 reads of 1,473 keys in bucket
  `415b04a6…` (the TCM dataset); music 0.
- `POST /documents/exists`: 0 requests in both recordings (the stand-in logs that route as a finding).
- **A5 (finding F2):** 12 of the 1,473 keys are absent from lab MinIO (stand-in 404) **and** from
  `fork_object_inventory`, so `serveObject` answers `RefusalObject` (`gateway.go:719-721`) → `GatewayRefused` →
  turn failure. The fork itself logs `Multimodal final answer skipped image load failure` and continues
  (`worker_stderr.log`, e.g. `…-27794ce599911080 kind=page page=361`, `…-0f819dab4069cf27 kind=stored`). Turns
  affected: `insomnia_acupoints` (4 keys), `low_back_followup` and its non-stream repeat (8). So 3 of 13 TCM turns
  would fail on the object route even after A1/A2 are admitted. Production MinIO (read-only `test -e` in
  `rf-minio-1`, `s3b/classify/a5_missing_keys_prod.txt`): **8 of the 12 exist in production** (a lab copy gap: the
  lab's object copy and inventory miss them) and **4 are absent in production too** (dangling image references the
  fork degrades around; register candidate, entry deferred to the design's decision on A5).

## 5. Findings

- **F1 (High, blocks every fork chat turn):** A1 and A2 are answer-only shapes the grammar has no leaf for; every
  recorded turn of both datasets sends A1, every TCM turn sends A2. A1c follows once A1 is admitted.
- **F2 (High for TCM, 3/13 turns):** A5, refused object reads of keys missing from storage and inventory, where
  the fork degrades per image. Two causes: 8 keys are a lab data gap (present in production), 4 are missing in
  production as well. Design question: a missing object is a backend miss (relay 404 → ordinary
  exception the fork swallows) or a refusal; today the inventory check cannot tell "not delegated" from "does not
  exist".
- **F3 (Medium, data-gated):** A4 and A6 are refused fork features that no lab or production-TCM data reaches (A4b is unreachable on Qdrant by code, R11)
  today. Each needs an admit-or-record decision in the design (operator rule: fork features are served).
- **F4 (Low):** R2's zero-hit retry and R8/R10 are admitted query-mode shapes with no answer-mode recording; the
  design's pins should reuse the query-mode recordings for them.
- **F5 (Medium, lab behaviour; outside the gateway):** every music turn selects five vision `region` chunks with
  empty `content` (`Evidence trace [prompt]` `removed:empty 0/0`), so `kb_prompt` keeps 0 evidences and the turn
  answers the dialog's `empty_response` after ~13 s. The throwaway dialog's `llm_setting` is `{}` (TCM has
  `vision_multimodal_answer` true and a reranker). Consequence: an S33 re-run would "pass" the gateway and still
  answer nothing; S33's pass criteria need a dialog configured like a real music chat, or this is recorded as a
  separate defect after one check against production's music dialog settings.
- **F6 (Low, from the handover's step-4 list, unchanged):** the turn log's `retire` is false on refusal; failed
  turns log at Info only.

## 6. Open items for the design (no proposals here)

1. Whether new leaves are answer-mode only (a delegation flag) or shared with query mode (§0: one grammar).
2. A1/A2's `doc_id` value clause under `Documents: nil`, and how a future document-scoped delegation would check it.
3. A1c's continuation: the re-query restarts A1's chain with an identical first page (`restartChain`).
4. A5: inventory miss vs. storage miss.
5. A4/A6: admit or record (A4b: record only). Pins: a response-check cell for each by-id family (S25, S26, A4, A6), since the classifier replays requests only (review r1 F2); A1 continuation cells after the first page and after the restart (review r1 F3); a one-value `page_num_int` A1 cell (review r1 F4).
6. Pins from `s3b/classify/{tcm,music}_store.jsonl` bodies (committed copies of `s3b/out/*/step0_store.txt`) (one per family × verdict cell), copied into
   `internal/forkquery/testdata` with provenance, mutation-tested.

## 7. Provenance

- Harness copy and compose: `s3b/record_answer_shapes.py`, `s3b/compose.record.yml`, `s3b/music_cases.json`.
- Runs: `s3b/out/tcm/` (14:50-15:12 UTC), `s3b/out/music/` (15:13-15:14 UTC); driver logs `s3b/out/*_driver.log`. `s3b/out/` is gitignored and stays local; the store logs are committed
  byte-identical as `s3b/classify/{tcm,music}_store.jsonl`.
- Classification: `s3b/zz_s3b_classify_test.go`, `s3b/classify.sh`, `s3b/families.py`, outputs `s3b/classify/`.
- Static sweep: `s3b/static_readers_explorer.md` (explorer agent, read-only; its R-numbers are kept above).
