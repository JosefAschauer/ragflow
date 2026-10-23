# Review of w2c_audit.md, round 1 (2026-10-23)

Reviewer: codex gpt-6-astra (profile: default), merged with an in-model verification pass. Every finding below was
re-checked against the code by the reviewer agent.
Codex raw output: `/tmp/claude-1000/-home-jo-rf-ragflow-go/30344ba4-bbbc-4a61-9ba1-360e4a76c91e/scratchpad/codex_w2c_audit_r1_30344ba4.out`
(exit 0, read-only sandbox; `git status` was unchanged after the run).
Scope: `docs/develop/audits/vision_critical_path_20261018/w2c_audit.md` (untracked), at HEAD `2c7f26259`. Read-only.

## Verdict

**ACCEPT WITH CHANGES.** Codex returned REJECT, based on F1. After verification, F1 is a false rationale in §4/§5 plus a
W2d scope dependency that the audit must name. It is fixable in the text and does not invalidate the enumeration. The
enumeration itself (readers R1 to R6, wire shapes, Go consumers) is substantially right. Before design, fix F1 and F2
in §4/§5, add the consumers in F3, and add the pin cells in F4.

## Impact checked

- CodeGraph `callers` (CLI, this session, both reviewers):
  - `serveQdrant` → `ServeHTTP` (`internal/forkquery/gateway.go:110`). The second `serveQdrant` hit,
    `internal/ingestion/forkindex/gateway.go:597`, is another package and not a `collectionKind` consumer.
  - `checkScroll` → `serveScroll`, test `shapeOf` (`gateway_test.go:438`).
  - `checkPoints` → `serveChecked`, `serveNeighbours`.
  - `serveChecked` → `serveScroll`, `serveQdrant`.
  - `serveScroll` → `serveQdrant`.
  - `checkRetrieve` → `serveQdrant`.
  - `Registry.build` → `Register` (`registry.go:136`).
- CodeGraph `impact collectionKind`: `checkQuery` (`shapes.go:501`), `checkScroll` (`:710`), `serveQdrant`,
  `serveScroll`, `answerIndex` (`gateway.go:544`), `shapeOf`.
- Codex also ran Serena `find_referencing_symbols`. It confirms the `serveChecked` closures are built only in
  `serveQdrant` (`gateway.go:216-219`) and `serveScroll` (`:412-430`). It found one more reader of the
  `collections` map, **`TestVisionCollectionsAreDerived`** (`gateway_test.go:1401-1419`), which audit §1/§3 miss (F3).
- `e.collections` is written only at `registry.go:210-214` and read at `gateway.go:156`, `gateway_test.go:452` and
  `gateway_test.go:1408/1414`.
- Fork side: literal sweep for `DocMetadataService`, `get_flatted_meta_by_kbs`, `get_metadata_for_documents`,
  `get_document_metadata`, `filter_doc_ids_by_meta_pushdown` and `_detect_symbol_domains`/`detect_symbol_domains` over
  `vision_sidecar/vendor` and the canonical workers. Each hit's enclosing function was traced to `run_turn`
  (`canonical_answer.py:561`, `:595`, `:604`) or `canonical_query.py`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | High | audit `:114-116` (§4 S27), §5 D1; `common/metadata_utils.py:225`, `:246`, `:265`, `:273-277`; `dialog_service.py:1277-1290`, `:1389-1393`, `:1462-1464`, `:1474-1480`; W0 §3.2 `"documents"` | §4 says the fork intersects the S27 candidate set with the scoped documents. It does the opposite: `apply_meta_data_filter` copies `base_doc_ids` and **extends** that list with the metadata matches (auto, semi_auto and manual all do this). Two more answer-path mechanisms reach documents outside the request's `doc_ids`. First, pinned prior-turn chunks: `resolve_plan_prior_chunks` takes no `scoped_doc_ids`. Second, the `hard_doc_ids` fallback: `retrieval_doc_ids = scoped or list(hard_doc_ids)`. All three feed `kb_prompt` (S26, `generator.py:691`) and enrichment (S28, `:1684`). | Scenario: a request with `doc_ids=[D1]` on a dialog whose manual meta filter matches D2. The fork scopes to `[D1, D2]`, and production serves D2. A delegation restricted to `[D1]` refuses D2's S26 with `RefusalRetrieve`, and the existing retrieval shapes refuse D2 as well. `GatewayRefused` is a `BaseException`, so it escapes `get_document_metadata`'s `except Exception` and the turn fails. Fix: remove the false intersection claim, and record as a W2d dependency that `Delegation.Documents` must cover the meta-filter union, the prior-chunk reuse and the `hard_doc_ids` fallback. Otherwise S26/S28 (see F2) and the existing `checkPoints(documents=true)` paths will refuse turns that production serves. The existing-path part is pre-existing W2d scope design, not a W2c regression. | VERIFIED (code paths); W2d's `documents` semantics are still open |
| F2 | Medium | audit §4 S26/S28 vs S27; §5 D1 | Under D1(a) every delegation may send S27. S27 deliberately skips the document restriction and returns the full payload (`id`, `kb_id`, `meta_fields`) of every document in the delegated datasets. The document checks on S26/S28 therefore protect nothing that S27 does not already expose to the same delegation. They only add F1's over-refusal risk. D1's rationale ("scope checks bind the reads to the delegation") holds for kb scope only. | Decide explicitly: (a) drop the document check on S26/S28 and keep kb scope, consistent with the operator's S27 rule; or (b) keep it as request-shape fidelity and say so. Under (b), add F1's cells to §6. | VERIFIED (audit §4 text; no document arm on S27) |
| F3 | Medium | audit §1, §3; `gateway_test.go:1401-1419`, `:452-470` | The enumeration of Go consumers misses two. (a) `TestVisionCollectionsAreDerived` asserts the exact collections map and `len == 1` for a non-vision delegation; D1(a) breaks both assertions. (b) `shapeOf` classifies every non-vision `/points` as `shapeRetrieve` (S17), so it would label S26 as S17. It also passes `kind` to `checkScroll`, so it needs the doc-meta kind for P-K4 and P-S27a/S28a. | Add both to §3, with the expected new map and a doc-meta arm in `shapeOf`. | VERIFIED |
| F4 | Medium | audit §6; `gateway.go:385-436`, `:496-539` | Pin cells are missing. **S28:** (a) a response point with an undelegated `kb_id`. P-S28b checks the request and P-S28d the response id, so a mutant that skips S28's response kb check survives both. (b) A positive document-restricted S28 answer with `id` and no `doc_id` → admitted. This kills a reused `checkPoints(documents=true)`. (c) An S28 continuation with an unseen offset → `RefusalContinuation`. **S26:** (d) no metadata, Qdrant `result: []` → admitted. This is the common `kb_prompt` case. (e) Collection missing, 404 → relayed. **D3 precondition:** (f) `/exists` answering `false` → relayed unchanged. **Chains:** (g) S27 naming datasets of two delegated tenants on the first tenant's collection → admitted (the §2 multi-tenant note). (h) A second first page of an identical S27 body after a completed chain → admitted, via `restartChain`. Both `get_flatted_meta_by_kbs`' outer loop and the two R2 callers per turn (`dialog_service.py:1282`, `:1448`) depend on this. **Cross-kind:** (i) S27/S28 bodies on `ragflow_<t>` and the vision collections → still refused, and hydration/document-scroll bodies on doc-meta → refused. Cell (i) kills a meta arm keyed on clause set instead of kind. Without it, a kb-only filter on the text collection would read whole datasets past `doc_id` scope and exclusions. | Add these cells. | VERIFIED |
| F5 | Low | audit `:168` (P-K4); `shapes.go:725-746` | P-K4 cannot kill its named mutant ("meta arm placed after the key switch"). The switch's `default` returns, so an arm after it is unreachable. Existing classifications stay the same, and only the new S27/S28 positive controls fail. | Name P-S27a/P-S28a as the killers of that mutant. P-K4 then guards "a meta arm placed before the switch must not reclassify existing cases". | VERIFIED |
| F6 | Low | audit §0, 3rd bullet; `route/route.go:418-437`, `:644`, `:699-701` | The audit says the route refuses reference-metadata enrichment "before any worker call". The `meta_data_filter`/`metadata_condition` refusals are pre-worker (`:418-437`), but the enrichment refusal runs after `Worker.Retrieve`, on `enrich && enrichmentReads(chunks)`. The conclusion still holds: the query worker never calls the enrichment reader (`canonical_query.py:614`; `chunk_api.py:531-597`). The citation `answers.go:166-169` points at the constants, not the refusal sites. | Correct the sentence and the citations. | VERIFIED |
| F7 | Low | audit §2 | The reach column has gaps and over-claims. (a) It omits `rag/advanced_rag/agentic_rag.py:969` (`_get_cached_metas` → `get_flatted_meta_by_kbs`) and `:529` (`filter_doc_ids_by_meta_pushdown`). Both are reachable only through `pick_documents` (`:500`), whose first statement is `return None` (`:509`), so they are dead. (b) It lists `dialog_service.py:4677`, `:4717` (`async_ask`) and `:4827` (`gen_mindmap`) as answer-path callers. The answer worker calls only `async_chat` and `rag_agent` (`canonical_answer.py:561`, `:595`, `:604`), so these are not reached. (c) It does not name `:5034` as `rag_agent` (the non-stream answer), which is why R2/R3 are also reachable outside `async_chat`. | Correct the reach column and record the dead `agentic_rag` readers with their evidence. | VERIFIED |
| F8 | Low | audit §0, last bullet; `registry.go:69`, `:210-214` | The claim that `ragflow_doc_meta_<t>` cannot equal a registered name fails for named ids. Tenant `doc` with dataset `meta` registers the vision collection `ragflow_doc_meta_vision`, which is also the doc-meta collection of a tenant named `vision`. `idPattern` admits `doc`, `meta` and `vision`. Under D1(a), one delegation holding both tenants maps the name twice, and the later `collections[...]` write wins silently. | Make `build` refuse colliding derived names, or narrow the claim to hex ids. Kb-scoped response checks contain any cross-read. | VERIFIED (string construction); needs named ids |
| F9 | Low | audit §5 D3; `doc_metadata_service.py:271-277`; `gateway.go:148-152` | D3 omits the option that keeps production parity: Go, the single mutation applier, creates the empty doc-meta collection for a delegated tenant (at registration or on `/exists`=false). As written, D3 fails every reference-metadata turn of a tenant without that collection, and production serves those turns. | List it as D3(b) so the operator chooses with both options in view. | VERIFIED |

Codex conclusions accepted without a separate finding: the recorded S26-S28 bodies agree with the serializer paths, no
further doc-meta wire shape exists on the answer or query path, completed chains are deleted so `maxChains` is not
exhausted by sequential scans, and D3's failure is disclosed.

## Verified clean

- Wire shapes against `w2c/recorded_doc_meta.json` and `vision_sidecar/vendor/rag/utils/qdrant_conn.py`:
  - `get` (`:1175-1201`) sends `with_vectors=["dense"]` for non-vision collections, and `_to_qdrant_point_id` (`:170-182`) keeps a 32-hex id unchanged.
  - `_build_filter` (`:530-584`) skips the dataset clause for metadata collections (`:533-535`) and maps a list to `MatchAny` and a str to `MatchValue` (`:573-576`). S28's `kb_id` is a `match.value`.
  - `_iter_scroll_points` (`:759-786`) sends limit 256, `with_payload` true and `with_vectors` false (`need_vectors` is false for `["*"]`, `:323-327`).
  - `search` calls `index_exist` on every call (`:1355`).
  - `_make_point` (`:859-867`) puts `id` and `kb_id` in the payload, and `_extract_point_id` (`:157-160`) prefers the payload `id`.
  - The leading `offset` is stripped by `serveScroll` (`gateway.go:394-401`), and `scrollLimit` is 256 (`shapes.go:20`).
- Query mode reaches no doc-meta reader (see F6 for the refusal's position). `metadataEnrichment` (`route.go:203-235`) mirrors `resolve_reference_metadata_preferences`, including not-a-list → empty set. `rag/nlp` and `chunk_api` do not call `_detect_symbol_domains`. Its other callers (`graphrag/general/index.py:1734`, `visual_graph_harvest.py:82`, `evaluation_api.py:325`, `coverage_api.py:235`) are not on the query or answer path.
- A chat request alone can turn enrichment on. `run_turn` passes `**req` through (`canonical_answer.py:491-561`), and `async_chat` resolves the setting with `request_payload=kwargs` (`dialog_service.py:1296`; `reference_metadata_utils.py:31-46`).
- R3: `QdrantConnection` has no `es` attribute, so the push-down returns `None` and R2 runs.
- `apply_meta_data_filter` returns before `metas_loader` when the method is `disabled` (`metadata_utils.py:220-221`). The lab's TCM dialog has `disabled`.
- R2 swallows `Exception` (`doc_metadata_service.py:995-997`), and so does `_detect_symbol_domains` (`vision_pipeline.py:153-155`). `GatewayRefused` escapes both, which is the S33 rationale.
- `get_metadata_for_documents` gets a non-empty id list on the answer path (`reference_metadata_utils.py:76-104`), so R5's kb-only variant is unreached and correctly refused.
- D3's `PUT /collections/<name>` is refused with `RefusalRoute` at `gateway.go:148-152`, before the collection lookup.
- `checkPoints` reads `doc_id` (`shapes.go:857-864`), so doc-meta needs its own point check, as §1/§3 say.
- `restartChain`/`settleChain` (`gateway.go:496-539`) forget a finished chain.
- R4's batch of 10 000 ids is about 350 KB, under `maxRequestBytes` (64 MiB, `gateway.go:61`).

## Tests touched

None. This round reviewed an audit; no code, tests or mutants were run.
