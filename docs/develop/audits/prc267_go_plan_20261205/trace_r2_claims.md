# Trace of sol r2 claims R2-1d, R2-1e, R2-4 and the decision-carrying rows of ENUMERATION.md §3

Read-only. Lab pin: `/home/jo/rf/ragflow_go` HEAD b91015db0 (vendored bytes = "lab bytes"). Prod pin: `ragflow_p1`
55f918263, read with `git show` (a scratch copy of `artifact_enrichment.py` and `visual_graph.py` went to the
session scratchpad). Not run: nothing executed; every verdict is by reading code. Line numbers are at the stated pin.

## R2-1d. Answer mode's bulk generation read

VERDICT: CONFIRMED (Codex's claim is right; §3 answer row and the Consequence bullet omit it).

ROWS: §3 answer row ("the same reads"), Consequence bullet for answer.

EVIDENCE:

- The bulk read is `KnowledgebaseService.get_vision_generations(kb_ids)` (prod `api/db/services/knowledgebase_service.py:495-501`),
  reached only through `Dealer._vision_collection_names` (prod `rag/nlp/search.py:283-305`, the call at `:294`).
  Body:
  ```
  @classmethod
  @DB.connection_context()
  def get_vision_generations(cls, kb_ids):
      """... one strict select (errors propagate)."""
      ids = list(dict.fromkeys(k for k in (kb_ids or []) if k))
      if not ids: return {}
      return {row.id: int(row.vision_generation)
              for row in cls.model.select(cls.model.id, cls.model.vision_generation).where(cls.model.id.in_(ids))}
  ```
  `_vision_collection_names` then names `vision_index_name(tid, kb_id, generation=generations[kb_id])` only for kb ids
  present in the dict, plus the legacy tenant name (`search.py:297-304`).
- Answer-path callers of `_vision_collection_names` at prod 55f918263: `search.py:651` (group collections), `:721`
  (sparse), `:824` (neighbours), `:1002` (collection_names); `api/db/services/vision_pipeline.py:3040` and `:5748`
  (lab bytes: `:3038`, `:5748`). Lab bytes have no DB read there (`vendor/rag/nlp/search.py:278-291` builds
  `vision_index_name(tid, kb_id)` from the request only), so the read is new at R2.
- (a) Column ABSENT in the lab knowledgebase table. `load_answer_modules` calls `narrow_models(fork_models(db_models),
  lab_schema(...))` (`canonical_answer.py:297`). `narrow_models` removes each absent column from `model._meta` and
  does `setattr(model, field.name, MaskedColumn(table, column))` (`:171-199`, set at `:196-197`). After R2 the vendored
  `db_models.Knowledgebase` carries `vision_generation` (prod `api/db/db_models.py:1322`), so it is masked. `MaskedColumn`
  is a data descriptor whose `__get__` raises `SideEffectDenied("schema_divergent:knowledgebase.vision_generation")`
  even for class access (`:117-124`, `instance is None` not special-cased). `cls.model.select(cls.model.id,
  cls.model.vision_generation)` evaluates `cls.model.vision_generation` while building the argument list, so it RAISES
  before any SQL. `SideEffectDenied` derives from `BaseException` (`canonical.py:43-44`), so no `except Exception` in
  search.py/vision_pipeline.py swallows it. Result: the whole answer turn fails closed, not None, not 0, not a default.
  Whether the lab MySQL has the column today: no. `vision_generation` appears in no Go file or `internal/entity`
  (`grep -rIl vision_generation` outside docs: empty), and the lab `db_models` bytes lack it.
- (b) Column EXISTS in the lab schema. The field is not masked, the SELECT-only user runs the SELECT
  and the function returns `{kb_id: int}` for existing rows. It is STRICT on errors (a DB error propagates, "never a
  silent 0") and LENIENT on a missing row: an id with no row is simply absent from the dict, and
  `_vision_collection_names` then emits no per-KB name for it (legacy name still added). It never raises on a missing row.
- Related fact (keeps the §3 answer row true): answer mode installs `cq.install_kb_adapters(KnowledgebaseService)`
  (`canonical_answer.py:342`), which replaces only `get_by_ids` and `get_by_id` with `KbRow` readers
  (`canonical_query.py:529-550`). `get_vision_generations` stays the real class method on the live ORM, so
  (a)/(b) above are what it does. `annotate_group_displays` (prod `search.py:1312-1316`) goes through the `KbRow`
  adapter and reads `kb.vision_generation`; `KbRow.__getattr__` raises `SideEffectDenied("kb_field")` for any name
  outside `KB_FIELDS` (`canonical_query.py:39-40,439-449`), even if the column exists. Its `except Exception`
  (`search.py:1317-1319`) does not catch a `BaseException`. So answer needs both an ORM column AND a `KB_FIELDS`/frame slot.

## R2-1e. Probe pure frames and enrich dry-run bypass the generation reads

VERDICT: CONFIRMED for both (by reading; neither was run). The §3 "SUSPECTED F1d" line can be settled for these two.

ROWS: the F1d SUSPECTED paragraph; Consequence bullets (the pure/dry-run paths are not among the failing paths).

EVIDENCE:

- Probe pure frames (`canonical_probe.py:188-214`, `PURE_FRAMES = symbol_maps, coverage_plan, ground, score` at `:30`).
  `ProbeWorker.pure` calls: `symbol_maps(lexicon, copy)` -> `fork_eval_copy._available_symbol_maps()`;
  `coverage_plan` -> `copy._available_symbol_maps()`, `corpus_coverage.load_symbol_map_probes`, `load_symbol_map_vocabulary_gaps`;
  `ground` -> `corpus_coverage.ground_rank`; `score` -> `copy._score_retrieval`, `copy._chunk_docs`. `fork_eval_copy.py`
  imports only `os`, `Path`, `common.file_utils`, `rag.utils.symbol_lexicon`. Prod 55f918263
  `rag/utils/corpus_coverage.py` and `rag/utils/symbol_lexicon.py`: grep for `vision_index_name|get_vision|vision_generation|
  KnowledgebaseService` finds nothing (imports: json, re, pathlib, logging, os, lru_cache,
  `common.file_utils`). No call reaches `search.py`, `KnowledgebaseService` or a KB row. The pure branch of `handle`
  (`:211-221`) never touches `cq.Binding`/`KbRow`.
  Caveat: the probe's `retrieve` frame (non-pure) goes through `cq.Worker.retrieve`, hits the same `_vision_collection_names`
  read as query, and is NOT bypassed. `load_probe_modules` still imports `api.db.services.vision_pipeline` (module import
  only; prod `_expand_query_with_symbols`, `:206`, has no KB/generation reference).
- Enrich dry-run (`canonical_enrich.py:939-953`, taken at `:~990` `if request["vlm_dry_run"]: return await dry_run(...)`
  before `TaskHandler(ctx)._run_artifact_enrichment()`). It calls only
  `artifact_enrichment.load_ordered_chunks_for_enrichment` (prod `:137`, reads `search.index_name(tenant_id)`, the TEXT index,
  `docStoreConn.index_exist` / search), `discover_artifact_groups` (`:478`), `discover_abstain_candidates` (`:645`),
  `has_required_ordinals` (`:122`), plus `grouping_effective_parser_config`. In prod 55f918263 `artifact_enrichment.py` the
  only generation sites are `:1550` (`restitch_group_displays`), `:1778` (group write), `:1868-1900` (GC); none is in the four
  functions above. `task_context.py` at 55f918263 has no `vision_generation`, `KnowledgebaseService` or `get_by_id` (grep empty),
  so `TaskContext(task=...)` constructing does not read it either. The handler lines that read the stamp and re-check
  (`task_handler.py:766-771`) are skipped because the handler is never run. Lab code before the dry-run split
  (`check_inputs`, `install_adapters`, `EnrichRun.install`) has no `vision_generation` reference
  (`grep vision_generation canonical_*.py`: none).
  One residual: `ci.install_vision_adapters` runs before the dry-run when `vision_model_config` is not None; it is lab code and
  does not read a generation (no match in `canonical_*.py`).

## R2-4. Does the visual-graph build write a vision collection

VERDICT: REFUTED as "VG writes vision points"; CONFIRMED as Codex stated it (VG only reads vision points, writes the TEXT
collection, and the Go gateway refuses vision mutations). The enumeration's §9 sentence that the VG holds the tenant lock
and is among the "writers of that collection" must drop VG from the vision-collection writers.

ROWS: §2 lock bullet, §9 candidate sentence (R2-4 in sol_r2_findings.md).

EVIDENCE:

- Prod 55f918263 `rag/visual_graph.py` (lab bytes identical in structure, line numbers 6 lower after `:2195`):
  every store mutation uses `index_name = search.index_name(tenant_id)` (the text collection): `:2201` sets it;
  delete `:2227`, insert `:2245` (build); `:2513` sets it again; delete `:2709`, insert `:2720`, update `{"rank_flt"}` `:2730`
  (rank/prune stage). Lab bytes: `:2195` sets, `:2221`, `:2239`; `:2507`, `:2703`, `:2714`, `:2724`.
- The vision collection is touched only in `_load_vision_points` (prod `:1904-1960`, lab `:~1898-1954`):
  `client.collection_exists` (`:1935`), `client.scroll` (`:1956`), and later `client.query_batch_points(collection_name=used_collection)`
  (`:744`, `:1234`, `:2052`). No `upsert`, `delete_points`, `set_payload`, `create_collection` or `delete_collection` call exists in the
  file (grep of `client.<method>(` lists only `scroll`, `query_batch_points`, `count`, `collection_exists`). `count` (`:1844`) is on the
  text index (`_count_marker_rows`, called with `index_name`).
- Prod step 4 adds only a read: `visual_graph.py:1920-1928`, `generation = KnowledgebaseService.get_vision_generation(kb_id)`,
  `None` -> RuntimeError, then `vision_index_name(tenant_id, kb_id, generation=generation)` for `collection_exists`/`scroll`.
- Go: `internal/ingestion/forkindex/gateway.go:894-910`: on a VG attempt a mutation against a vision collection is refused
  ("a visual-graph attempt writes no vision collection", `:908`). `forkindex/visualgraph.go:169-170` refuses an attempt that carries
  `VisionCollection` or `VisionSettings`; `:185-187` lists the readable vision names, ONLY the gen-0 per-dataset name
  `<collection>_<kb>_vision` and `<collection>_vision`. `forkrun/visualgraph.go:289-294` `visualGraphRequest` sends only the text
  `Collection`. Consequence for design: even a read of `..._g{N}_vision` is refused as "foreign collection" (`gateway.go:911-913`)
  until `vgVisionReads` learns the generation name.

## EXTRA (i). Go fork task dict and the sidecar's check of it

VERDICT: CONFIRMED, open key set for index and enrich.

EVIDENCE:

- Go `forkTask` (`internal/ingestion/forkrun/runner.go:1098-1106`) is a `map[string]any` with 22 keys; the request field is
  `Task json.RawMessage` (`internal/visioncanonical/index.go:94`, `enrich.go:45`), so Go does not constrain keys.
- Sidecar index `read_index_request` (`canonical_index.py:229-257`): `fields(request, REQUEST_FIELDS)` exact; `request["task"]` is only
  `isinstance dict` with `tenant_id/kb_id/doc_id` equal to scope, `identifier(task["id"])`; `check_vision_inputs` (`:186-214`) reads `name`,
  `size`, `parser_id`, `type`, `parser_config`, `kb_parser_config`, `language`, pages. No `set(task) == ...` check. The dict reaches the fork
  as `task=request["task"]` (`:~904`).
- Sidecar enrich `read_enrich_request` (`canonical_enrich.py:280-300`): same shape; additionally `"generation" in task` must equal
  `scope["generation"]` (`:290-291`). Key `vision_generation` is a different key and passes.
- If Go sent `vision_generation` in the index/enrich task dict today: ACCEPTED and carried into the fork's task, ignored by lab-owned
  code; Go's own golden (`go_vision_index_request.json`, `go_toc_index_request.json`, 22-key task) would need the new key.
  After R2, prod `task_vision_generation(task)` reads it.

## EXTRA (ii). `canonical.py:65-67 fields()` exact-key checks

VERDICT: CONFIRMED (`set(value) != set(expected)` -> `BoundaryError("envelope_fields")`).

Request dicts that go through it (call sites, `grep -n "[^_a-z]fields(" canonical_*.py`):

- index: request `REQUEST_FIELDS` (`canonical_index.py:229`), scope 4 keys (`:233`). Not task.
- enrich: request (`canonical_enrich.py:280`), scope (`:284`). Not task.
- plan: request `REQUEST_FIELDS` (`canonical_plan.py:58`), scope (`:63`), `doc` `DOC_FIELDS` (`:87`), chunking config (`:106`).
- vg: request (`canonical_vg.py:80`), scope 2 keys (`:84`), task `TASK_FIELDS` (`:88`).
- query/probe: start frame (`canonical_query.py:139`), request frame (`:235`), `models` (`:255`), `params` (`:269`), each kb `KB_FIELDS`
  (`:344`, via `read_kbs`, also called by answer at `canonical_answer.py:447`), embedding-check frame (`:310`) and its kb (`:313`).
- probe pure frames: `:101,118,133,190`.
- admit (`canonical_admit.py:40,50,60,62`), abstain (`canonical_abstain.py:134,141`), validate (`canonical_validate.py:97,104,122`),
  answer (`canonical_answer.py:76,90,331,545,788,811,827`), bootstrap settings (`canonical_bootstrap.py:701`).

## EXTRA (iii). Closed sets and an extra `vision_generation` key

| Closed set | Behaviour on an extra key `vision_generation` |
|---|---|
| vg request top level (`canonical_vg.py:21-22`) | REFUSED `envelope_fields` |
| vg `scope` (`:84`, 2 keys) | REFUSED |
| vg `task` `TASK_FIELDS` (`:23-24`, 6 keys, `:88`) | REFUSED. Today the only carrier would need `TASK_FIELDS` and Go `VisualGraphTask` extended. |
| vg `dataset_lookup` row (`:264-274`) | Not a request dict. `get_by_id` returns `SimpleNamespace(id, tenant_id, parser_config)`, installed as `task_handler.KnowledgebaseService.get_by_id` (`:382`); a read of `.vision_generation` would be `AttributeError`, not a denial. `visual_graph._load_vision_points` calls the class method `get_vision_generation`, which is NOT adapted: its DB connect is denied by `peewee.Database.connect = deny` (`canonical_bootstrap.py:713-715`, the pattern the lab uses in index/enrich/vg/plan modes) -> `SideEffectDenied`. |
| plan request `REQUEST_FIELDS` (`canonical_plan.py:21`, 9 keys), `scope`, `DOC_FIELDS` | REFUSED |
| plan `Knowledgebases(Closed)` (`:249`, bound to `get_kb` `:193`) | Answers only `get_by_id`; `Closed.__getattr__` returns `deny` (`canonical.py:52-58`), so `get_vision_state` raises `SideEffectDenied("side_effect_denied")`. The adapter's `get_kb` returns `SimpleNamespace(id, parser_config)` from the request's `kb_parser_config`. `bulk_insert` (`:199-205`) keeps each inserted row as a deepcopy, so a stamped `task["vision_generation"]` would be recorded, not refused; the plan result returns no stamp (per §3). |
| query/probe/answer kb `KB_FIELDS` (`canonical_query.py:39-40`; Go `FrameKB`, `internal/forkquery/route/frame.go:95-107`) | REFUSED `envelope_fields` on the sidecar (`:344`, `fields(kb, KB_FIELDS)`); also Go's own `decodeResult` uses `DisallowUnknownFields` for results, not requests. A new key needs `KB_FIELDS` and `FrameKB` changed together. |
| `KbRow` (`:439-449`) | Built only from `KB_FIELDS`; any other attribute read raises `SideEffectDenied("kb_field")`, even if the request carried the key (it cannot: `fields` refuses first). |
| index/enrich `task` | ACCEPTED (open set); see EXTRA (i). |

## Impact checked

Commands run (all read-only):

- `sed -n 100,155p` of `ENUMERATION.md`; `sed -n 31,140p` of `sol_r2_findings.md`.
- `git -C /home/jo/rf/ragflow_p1 grep` / `show 55f918263:<path>` for `knowledgebase_service.py:405-530`, `rag/nlp/search.py:270-320,1290-1330`,
  `api/db/services/vision_pipeline.py` (grep), `api/db/db_models.py` (grep), `rag/utils/corpus_coverage.py`, `rag/utils/symbol_lexicon.py`,
  `rag/svr/task_executor_refactor/artifact_enrichment.py` and `rag/visual_graph.py` (scratch copies, grep and sed), `task_context.py` (grep).
- Reads of lab `canonical_answer.py:90-215,325-350,420-450`, `canonical_probe.py:20-225`, `canonical_enrich.py:270-320,920-1000`,
  `canonical_index.py:180-262`, `canonical_vg.py:15-30,80-100,255-280`, `canonical_plan.py:19-24,185-262`, `canonical_query.py:30-60,305-350,425-560`,
  `canonical_bootstrap.py:755-780`, `canonical.py:36-70`, `fork_eval_copy.py`; Go `forkindex/gateway.go:890-925`, `forkindex/visualgraph.go:165-195`,
  `forkrun/runner.go:1098-1107`, `forkrun/visualgraph.go`, `forkquery/route/frame.go:77-110`.
- `grep -rIl vision_generation` over the lab tree outside docs (empty); `grep -n "[^_a-z]fields(" canonical_*.py`; `grep -n narrow_models`.
- CodeGraph CLI was not used: these were literal and file-pinned reads at two pins (prod at a non-checked-out commit, which the index does not cover);
  the lab pieces are one-hop lookups already named by file and line in the enumeration. No call-graph claim is made beyond the named line reads.
- Not verified: nothing was executed, so the `SideEffectDenied` propagation through `thread_pool_exec` (a `BaseException` in an executor thread) is
  by reading `BaseException` semantics, not a run; the lab MySQL column state is inferred from the absence of the column in Go entities and lab `db_models`,
  not from a live `information_schema` query (containers not touched).
