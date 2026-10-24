# S3c design: gateway grammar for the answer path's section reads, object misses and by-id vision reads (2026-10-24)

Revision r1 (design only, no code; review r1 `review_s3c_design_r1.md` ACCEPT WITH CHANGES, findings 1-10 verified
and applied; N1 root-caused and registered as RC-28, the A5 keys explained and RC-29 registered). Input: `s3b_audit.md` r1 (§3, §4, §6) and `review_s3b_audit_r1.md`. Route:
this design → codex-code-reviewer TIER complex → implement in `/home/jo/rf/ragflow_go-s3c` → review (cap 2) → merge →
deploy (W2d procedure) → S33 re-run. New shape ids: **S29** (A1, section page window), **S30** (A2, continuation
pull-in).

## 0. Hard facts (verified in this session, 2026-10-24)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` at `66c4076a9`, `vision_sidecar/` clean. The
  lab api runs the W2d binary; every fork chat turn that reaches the section step fails with `gateway_refusal`.
- One grammar, one gateway, two registration sites: query mode `route.go:615` registers `Documents: docIDs` (a
  document-restricted delegation exists **today**); answer mode `chat_fork.go:180` registers `Documents: nil`.
  W2c's S26-S28 were added to the shared grammar without a mode flag (doc-meta collections are built for every
  delegation, `registry.go` build).
- Fork readers (vendored, read in this session): A1 = `PageChunks.prefetch` (`section_evidence.py:71-100`; condition
  `{"doc_id": <str>, "page_num_int": sorted distinct ints, "available_int": 1, "must_not": {"exists":
  [artifact_group_kind, compile_kwd, navigation_kind_kwd]}}`, the three exclusions unconditional); its callers run
  inside one `thread_pool_exec` per step (`resolve_references_sync` `:260`, `assemble_groups_sync` `:425`), so a
  turn's section reads are sequential. The `asyncio.gather` in `dialog_service.py:2716-2746` is grounding (LLM),
  not a store read. A2 = `vision_pipeline.py:4268-4294` (`{"doc_id": <str>, "page_num_int": int(page)+1,
  "available_int": 1, "must_not": {"exists": navigation_kind_kwd}}`), one awaited call per chunk, wrapped in
  `except Exception` (a refusal escapes).
- Chain evidence (`s3b/classify/tcm_store.jsonl`): every A1 continuation follows its own chain's first page (0
  interleavings across all tokens). Example chain `sinusitis_a` seq 190 F → 191 C (offset `88e6603d-…`) → 193 F
  (identical body) → 194 C (same offset). Review r1 F3's "first page three times" is an **A2** body
  (`herpes_table` seq 1188/1190/1200, doc `98f51b90…` page 406, single page, no continuation): three selected chunks
  of page 405 each pull page 406, sequentially.
- Object reads: the worker turns **any** non-200 into `RuntimeError` (`canonical_query.py:449-451`), which the fork
  swallows per image; only 403 + `X-Lab-Refusal` becomes `GatewayRefused`.
- `image_width > 0`: **0** points in every lab vision collection (9 collections, about 57k points, including the
  lab-ingested tenant `b6d5c4fe…`, whose payloads lack the key entirely) and **0** in every production vision
  collection (8 collections, about 92k points; read-only count through `ragflow_test`). Root cause: `build_vision_points`
  sets it on the page unit (`task_executor.py:1314`) but the stored `payload` dict (`:1423-1441`; production
  `:1424-1442`) does not copy it. R6's patch grounding (`search.py:808-815`) therefore never runs anywhere (finding
  N1, registered as **RC-28**).
- The 12 A5 keys are **derived** page images (`kind=page`, `<kb>-xxh64("vision::<doc>::<page>")`,
  `vision_pipeline.py:2763-2772`) and stored region crops (`kind=stored`); no stored point names any of them in
  `img_id`/`display_img_id` (read-only scroll, production text and TCM vision collections). The 4 missing in
  production are pages 359-362 of the EPUB `4dcff8ae…` (`Acupuncture Physical Medicine - Seem, Mark.epub`), which has 0
  page-scope and 351 region-scope vision points: the fork derives page images for a document that has none
  (registered as **RC-29**). The 8 present in production belong to two PDFs (`0870d1fe…`, `16c0ee6c…`).

## 1. Impact checked

CodeGraph `callers`, this session; Serena not needed for the Go symbols (no method values among them). Python method
values (`doc.pages.prefetch` at `section_evidence.py:239/:304/:324/:380/:417`) were read in source (CodeGraph misses
them, review r1).

| Symbol | Callers | Reach of the change |
|---|---|---|
| `parseFilter` | `checkFilter`, `checkVisualGraphFilter` | every filtered query and scroll |
| `checkFilter` | `checkHybrid`, `checkDenseOnly`, `checkMaxSim`, `checkVisionSparse`, `checkScroll` | S2/S10/S13/S15, S14, S16-S23 |
| `leafSpec` values | the five leaves (`shapes.go:229-245`) + two new | each existing leaf gets `valueRequired` empty → scalar clauses stay refused |
| `filterMatchKeys` | `checkScroll` | scroll dispatch only |
| `checkVisualGraphFilter`, `checkMetaFilter` | `checkScroll` | S24 gains a value-clause refusal; `checkMetaFilter` has its own clause reader, untouched |
| `restartChain`, `useOffset`, `settleChain` | `serveScroll` | unchanged (§2.3) |
| `Admitted` / `Refused` | answer turn log (`chat_fork_stream.go:51`, `:100`); `Refused` also `route.go:631` | a 404 adds a counter, no ledger entry, in both modes |
| `checkScroll` | `serveScroll`, test `shapeOf` (`gateway_test.go:501`) | text/vision/doc-meta scrolls |
| vision `POST /points` gate (`serveQdrant` `gateway.go:216-228`) | `ServeHTTP` | S25 and A6 |
| `serveObject` | `ServeHTTP` | every object read (query and answer mode) |
| `forkRelay` (`chat_fork_stream.go`) | answer turn | slice L only |

Pins that change verdict: `gateway_test.go:1670` "key outside the inventory" and `:1672` "key of another dataset's
bucket" (`RefusalObject` → 404: the key is not inventoried under the requested bucket), and `:1860-1861` "neighbour
fetch without the visual graph" (`RefusalRoute` → admitted) together with that test's `forwarded == 0` assertion
(`:1863`). The "object of a non-delegated doc" pin (`:1673`) keeps `RefusalObject` (§2.4).

Texts that go stale and are edited with the code: `vision_sidecar/QUERY.md:132-136` (shape list "S1-S25 … S26-S28";
object route line), the package doc `registry.go:5-8`, and the `Delegation.VisualGraph` doc `registry.go:52-55` (it
says the flag admits the neighbour fetch).

## 2. Decisions

### 2.1 Shared grammar, no mode flag (audit §6 item 1)

S29 and S30 join the shared grammar, as S26-S28 did. A mode flag would add a `Delegation` field, a second writer
contract and a second admission path for no scope gain: both leaves check `kb_id` against the delegation, `doc_id`
against its documents when it names any, and every answer page through `checkPoints(documents=true)`
(`serveScroll` passes `true` for text shapes). Readers reached: S29 → R12/R13 (`PageChunks.prefetch`, also via the
lazy `PageChunks.get`); S30 → R14. Query-mode workers send neither (their readers are `chunk_api.py:531-597`), so
for query mode the change is a widening by two scope-checked shapes, nothing more.

### 2.2 Value clauses in the leaf grammar (audit §6 item 2)

- `parseFilter` also reads `matchValueClause` and returns a third map `values` (key → scalar). A key may appear
  once across match-any, match-value and is_empty; a repeat is `RefusalFilter`.
- `leafSpec` gains `valueRequired []string`. `checkFilter` runs `sameKeys` on the value set for **every** leaf,
  right after `parseFilter` and before any scope check, so the five existing leaves (empty list) refuse any scalar
  clause with `RefusalFilter`, the same code as today, and a value clause plus a foreign `kb_id` stays `filter`.
  `checkVisualGraphFilter` refuses any value clause.
- Typed keys in `checkFilter`:
  - `doc_id` as a value: treated as the one-element list `[v]` on the existing doc branch (`shapes.go:298-308`):
    in `e.docs` when the delegation names documents (`RefusalDocScope`), else a non-empty string. This **is** the
    document-scoped check the audit asked about: query-mode delegations already carry documents.
  - `page_num_int`: as match-any, a non-empty list of non-negative JSON integers (`limitValue`); as a value, one such
    integer. No upper bound on the list (recorded up to 302 values; the 64 MiB body limit bounds it).
  - `kb_id` stays match-any against the delegation (`RefusalKBScope`).
- New leaves:
  - `sectionPagesLeaf` (S29): `valueRequired doc_id`; `anyRequired kb_id, page_num_int`; `emptyRequired
    artifact_group_kind, compile_kwd, navigation_kind_kwd`; `availableInt`.
  - `continuationLeaf` (S30): `valueRequired doc_id, page_num_int`; `anyRequired kb_id`; `emptyRequired
    navigation_kind_kwd`; `availableInt`.
- Dispatch: `filterMatchKeys` becomes a helper returning the match-any keys and the match-value keys. `checkScroll`
  adds, after the `id` cases and before `default`: `values[doc_id] && any[page_num_int]` → S29;
  `values[doc_id]` → S30. A crafted mix (value `doc_id` plus `id`) lands on an `id` leaf, which refuses the value.
  The vision and doc-meta branches are unchanged (a vision S29/S30 body reaches `groupLeaf` and is refused).
- Counters unchanged (`text_scroll`).

### 2.3 A1c continuation (audit §6 item 3): no code change

`serveScroll` strips `offset` and checks the first page, so S29/S30 continuations need no grammar of their own. The
recorded sequence F C F C is covered: the last page answers `next_page_offset: null`, `settleChain` leaves the run
without offsets and deletes the chain (`gateway.go:572-574`); the identical re-query's `restartChain` then opens a
new run with nothing pending, so nothing in flight is cancelled. An offset is orphaned only when a first page of the
same chain arrives while that chain still has a page in flight or an offset pending: two identical first pages at
once, or a restart before a continuation's answer (`settleChain` ignores an earlier run, `gateway.go:566`;
`TestScrollStaleContinuationRecordsNothing`). §0 shows the readers are sequential within a turn and the store log
has no interleaving, so neither occurs. Pins cover both continuations (§3).

### 2.4 A5 object misses (audit §6 item 4)

`serveObject` after the bucket check:

1. Count inventory rows for `(kb_id = bucket, bucket, object_key)` **without** the document restriction.
2. Count 0 → **404** with no marker, and `admit("object_missing")`, so the answer turn log shows the degradation
   (query mode logs only `Refused`, so there a miss is silent, as the fork's own skip is). The worker raises
   `RuntimeError`, the fork skips that image (as production does for RC-29). No storage read happens for a key the
   inventory does not list; nothing is served from outside the inventory.
3. Count > 0 and the delegation names documents → the existing restricted count; 0 → `RefusalObject` (the key
   belongs to another document of a delegated dataset: a real scope violation, kept as a refusal).
4. Otherwise `admit("object")` (moved here from before the count, so it counts only reads that reach storage) and
   read the object as today. Inventory hit with a storage error stays `backendFailure` (502), also an ordinary error
   for the worker; pinned as is.

A foreign bucket stays `RefusalObject`. `vision_sidecar/QUERY.md` (object route line) gains: a key the inventory
does not list answers 404, an ordinary error. The 404 reveals only whether the inventory lists a key in a dataset the
user is already authorized for.

Lab import gap (cause found, §0): `labdata.ImageRefs` (`selection.go:117-150`) copies only objects a point names in
`img_id`/`display_img_id`, but the fork's answer path also derives page-image keys (`vision::<doc>::<page>`) that
no point names. Fix in the import, not by hand: for each copied document with page-scope vision units, add the
derived page-image ref of every page that has one, and inventory it (the export's object refs and the importer's
inventory rows together); pin the derivation against the fork's formula. Then re-run the import's object step for
TCM (backups first); the 8 keys of `s3b/classify/a5_missing_keys_prod.txt` present in production must land in lab
MinIO and `fork_object_inventory`. The `kind=stored` keys among them (`0f819dab…`, `f9a896d0…`, `fcf27997…`,
`ffb754b9…`) are not named by any stored point either; the import change must find their reference (region crops
saved by `image2id` under the unit id) before it is reviewed, or the design records them as open. The 4 keys missing
in production are RC-29 (register): no lab data step.

### 2.5 A4, A6, A4b (audit §6 item 5)

- **A6 admitted.** R16 (`_hydrate_group_members`) fetches vision points by id with `with_vector false` whenever
  group chunks exist, which has nothing to do with the visual graph. The vision `POST /points` route drops its
  `VisualGraph` gate (a vision collection is only in `e.collections` when `Vision` is set, `registry.go` build) and
  keeps `checkNeighbourFetch` and `serveNeighbours` (kb refusal; documents filtered under a restriction). The comment
  "Only the visual-graph expansion fetches vision points by id", the counter's comment and the docs listed in §1 are
  updated; the counter name `vision_neighbours` stays (log continuity). R16 sends `with_payload: true`,
  `with_vectors: false` (`vision_pipeline.py:2889-2941`), the S25 body shape.
- **A4 recorded as an open refusal (operator decision 2026-10-24: admitted together with the RC-28 fix).** A4 cannot be reached on any lab or
  production data (§0: no point carries `image_width`), so an admission could be pinned only on a source-derived
  body and never exercised on the runtime path. After the A6 change its refusal is uniformly `with_vector`
  (`checkNeighbourFetch`), pinned with the body from `qdrant_conn.py:1203-1221`. It is refused before forwarding,
  so it needs no response-check cell. Finding **N1** is registered as RC-28 with production fix steps. Admitting A4
  (`with_vector: ["vision_late"]` on the vision by-id route, answer checked by `checkPoints`) belongs to the lab
  change that re-vendors the RC-28 fix, so the two land together (RC-28 says so).
- **A4b recorded only:** unreachable on the Qdrant answer path by code (audit R11). No pin beyond the existing
  `with_vector` refusal of `hydrationLeaf`.

### 2.6 Slice L (handover step 5, separate small slice)

`forkRelay` reads `terminal.Retire` before the refusal return when `terminal` is non-nil (the worker retires on
`GatewayRefused`, `canonical_answer.py:349-350`; a refusal can arrive with a killed or timed-out worker and a nil
terminal, since the refusal branch `chat_fork_stream.go:100` runs before the `err` and nil checks), and the turn log
is `Warn` when `outcome` is not `final`.

### 2.7 F5 (music `empty_response`)

Outside the gateway. Before the S33 re-run: compare the throwaway dialog's `llm_setting` and `prompt_config` with
production's music dialog (read-only) and either configure the lab dialog the same or record F5 as a lab defect,
so S33 has meaningful pass criteria.

## 3. Pin table (one pin per cell)

Bodies copied into `internal/forkquery/testdata/answer_requests.json` with provenance (source file, `seq`,
`label`, `req_sha256`), like `doc_meta_requests.json`. Responses are synthetic (the recording kept none) and come
from the test's fake Qdrant. Every pin is mutation-tested (the named mutant must turn it red).

| # | Cell | Source | Expect | Mutant that must fail it |
|---|---|---|---|---|
| P1 | S29 multi-page, TCM | tcm seq 175 (`sinusitis_a`, 27 pages) | admitted, `text_scroll` counted | drop the S29 dispatch case |
| P2 | S29 one page (lazy `get`) | tcm seq 202 (1 page, as a list) | admitted | require `len(pages) > 1` |
| P3 | S29 music (the S33 control's third body) | music seq 20 (6 pages) | admitted | — (second dataset; covered by P1's mutant) |
| P4 | S29 recorded drain and restart | tcm 190, 191, 193, 194; fake answers an offset on 190/193, `null` on 191/194 | all four admitted, chain forgotten after 194 | skip `restartChain` on first pages (190's answer then records nothing, so 191 is refused `continuation`) |
| P5 | S29 pending offset of a superseded run | synthetic on P1: run 1 answers offset X (pending), the first page again answers Y | continuation X → `continuation`, Y admitted | keep offsets across runs (also `TestScrollRestartForgetsEarlierOffsets`, `gateway_test.go:1148`) |
| P6 | S30 | tcm seq 154 | admitted | drop the S30 dispatch case |
| P7 | S30 repeated identical first page | tcm seq 1188/1190/1200 | three admitted | — (A2 restart, review r1 F3; covered by P4's mutant) |
| P8 | S29 restricted, doc in scope (positive control) | P1 body, `Documents` = its doc | admitted | refuse a value `doc_id` under a restriction |
| P9 | S29 and S30 doc out of scope | P1/P6 bodies, `Documents` = another doc | `doc_scope` each | ignore the value `doc_id` on the doc branch |
| P10 | S29 and S30 foreign `kb_id` | P1/P6, kb replaced | `kb_scope` each | skip the kb check for the new leaves |
| P11 | S29 bad page values | P1 with `"3"`, `3.5`, `-1`, `1e2` | `filter` each | accept any JSON number |
| P12 | S29 empty page list | P1 with `[]` | `filter` | accept an empty list |
| P13 | S29 exclusions and keys | P1 without `compile_kwd`; P1 plus an extra match key | `filter` each | make `compile_kwd` optional; add an optional key |
| P14 | S30 bad page and shape | P6 with page as list, `"86"`, `86.5`, `-1`; without the navigation exclusion; plus an extra key | `filter` each | accept any JSON number; drop the exclusion requirement |
| P15 | S29/S30 bad `doc_id` value | P1 with `""`, `3`, `{}` | `filter` each | accept a non-string value |
| P16 | Duplicate key across value and any | P1 with `doc_id` twice | `filter` | none killable (`sameKeys` also refuses): defence in depth, recorded |
| P17 | Regression, query leaves | recorded S2 hybrid body with `doc_id` as a value | `filter` | give `textSearchLeaf` a `valueRequired doc_id` |
| P18 | Regression, scroll dispatch | recorded S16 body with `doc_id` as a value (dispatched to S30) | `filter` | let S30 accept a missing `page_num_int` |
| P19 | Regression, S24 | recorded S24 body plus a value clause | `filter` | drop the value refusal in `checkVisualGraphFilter` |
| P20 | Refusal order | P1 with a foreign `kb_id` and an extra value clause | `filter` (not `kb_scope`) | run the value-set check after the scope checks |
| P21 | Wrong collection | P1/P6 bodies on a vision and on a doc-meta collection | `filter` each | dispatch S29/S30 before the kind cases |
| P22 | Response check S29 | P1, fake answers a point of a foreign `kb_id` | `scroll_scope` | skip the kb check in `checkPoints` |
| P23 | Response check S30, restricted | P6 with `Documents` = its doc, fake answers a point of another doc | `scroll_scope` | `documents=false` for text scrolls |
| P24 | A refused S29 page leaves no state | P10 then P1 | P1 admitted as a first page; ledger holds exactly `kb_scope` | — (existing chain/ledger behaviour; covered by the ledger assertion) |
| P25 | A6 without the visual graph | recorded S25 body, `noVisualGraph` | admitted `vision_neighbours`, forwarded once (flips `:1860-1863`) | restore the `VisualGraph` gate |
| P26 | A6 response check | P25, fake answers a foreign-kb point | `neighbour_scope` | skip `checkPoints` in `serveNeighbours` |
| P27 | S25/S26 response checks | existing `TestNeighbourFetchIsCheckedAfterTheRead` (`:1376`), `TestDocMetaByIDIsCheckedByDataset` (`:1578`) | unchanged | — (named for review r1 F2) |
| P28 | A4 refused | source body `{"ids":[…],"with_payload":true,"with_vector":["vision_late"]}`, with and without the visual graph | `with_vector`, nothing forwarded | admit a list `with_vector` |
| P29 | A5 key not inventoried | existing `:1670` | 404, no marker, `object_missing` counted, `object` not counted, no ledger entry, zero storage reads | restore the refusal; read storage before the count |
| P30 | A5 key inventoried under another bucket | existing `:1672` | 404 as P29 | count without the bucket |
| P31 | A5 key of another doc, restricted | existing `:1673` | `object_scope` | drop the restricted count |
| P32 | A5 foreign bucket | existing `:1671` | `object_scope`, no inventory query | drop the bucket check |
| P33 | A5 inventoried, storage error | fake reader error | 502, `object` counted | map the error to 404 |
| P34 | Slice L, refusal with a terminal | service test, refusing fake whose terminal has `Retire` | log `retire` true at Warn | read `Retire` after the refusal return |
| P35 | Slice L, refusal with a nil terminal | refusing fake that ends with an error and no terminal | no panic, `retire` false, Warn | drop the nil guard |
| P36 | Slice L, final turn | normal fake | Info level | log every turn at Warn |

Classifier re-run (`s3b/classify.sh` against the new package): every A1/A1c/A2 row admits; the S33 control
classifies S21, S21, S29.

## 4. Open after this design

- RC-28 (patch grounding dead) and RC-29 (derived page images for documents without page units) are in the
  register for the production session; A4's admission rides on the re-vendored RC-28 fix.
- The `kind=stored` keys' reference (§2.4), settled in the import change.
- Psychology and music follow-up turns stay unrecorded (same path by code).
