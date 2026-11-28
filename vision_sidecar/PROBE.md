# Probe mode wire contract (`fork-probe.v1`)

The fork's coverage and evaluation jobs' retrievals and their pure computations in a long-lived worker (WP9,
`docs/develop/audits/readiness_20261107/wp9_design.md` §3.2). A probe worker is a query worker (`QUERY.md`):
the same process rules, frames, start frame, `ready` frame, result envelope and read gateway, with the
differences below. Go's job runner is the only client (its own pool, `fork_sidecar.probe`); the interactive query
pool never carries `legs`, and query mode's code paths are unchanged.

## Process

- Start: `/lab-python/bin/python -B /sidecar/canonical_probe.py`. stderr names it `canonical-probe`; the `ready`
  frame announces `"protocol": "fork-probe.v1"`.
- Isolation: `canonical_bootstrap.isolate("probe")` (`PROBE_MODE`, long-lived): query mode's isolation and reads
  (the rerank key) plus answer mode's read-only operator symbol maps (`_symbol_map_reads` over
  `/config/symbol_maps`, `RAGFLOW_SYMBOL_MAP_PATHS` set when mounted). No database endpoint.
- At start the worker loads the fork modules it needs beyond query mode's (`rag.utils.corpus_coverage`,
  `rag.utils.symbol_lexicon`, `api.db.services.vision_pipeline`, origin-checked) and reads, once for its life, the
  map files, the fork's map names and the lexicon: a map file added later is not admitted (as in answer mode).
  All of this runs before `ready`: the lab image's probe worker reported import 24.1 s and 1,494 MiB RSS at
  `ready` (test world, stub models, 2026-11-10), against the query worker's about 1.5 GiB.
- The fork's scorer and map-name resolution come from `fork_eval_copy.py`, a statement-equal copy of
  `evaluation_api.py` `_gold_citations`, `_normalized_title`, `_doc_identity_match`, `_chunk_docs`,
  `_score_retrieval` and `coverage_api.py` `_symbol_map_dirs`, `_available_symbol_maps`: the two route modules
  construct the app at import and cannot be imported in the lab runtime (`KeyError: 'hosts'`).

## Frames (parent → worker)

Every request frame has `type` and `request_id` (`[A-Za-z0-9_.:-]{1,128}`). Any other `type` (including
`embedding_check`) or a missing/invalid `request_id` is a protocol error: `fatal` `frame_type` / `identifier`.

### retrieve

Query mode's `retrieve` frame (`QUERY.md`) plus one required top-level key:

```json
"legs": {"symbol_domains": null | ["d1", "d2"], "retrieval_by_children": false}
```

- `legs` is read first: missing, not an object, a missing or extra key, `symbol_domains` not `null` and not a
  non-empty list of distinct strings in sorted order, or `retrieval_by_children` not a JSON boolean (`0`, `"false"`,
  `null` are refused) → `boundary` `legs`. The rest of the frame is then validated by query mode's `read_request`.
- With a list, the worker expands the question with `_expand_query_with_symbols(question, domains=set(list))` and
  passes `symbol_domains=set(list)` to `Dealer.retrieval` (the alias leg), as `evaluation_api._retrieve` does; with
  `null` neither (`coverage_api._retrieve`, `evaluation_api._retrieve` without domains). `retrieval_by_children`
  `false` skips it (the jobs' `_retrieve` never applies it). `rank_feature` stays `None`; `vector` is popped.
- The jobs send `page 1`, `size 10`, `similarity_threshold 0.0`, `vector_similarity_weight 0.3`, `knn_top_k 10`,
  `knn_num_candidates 2048`, no reranker, `highlight false`, `include_knowledge_compilation true`, `doc_ids null`:
  with `rerank_mdl=None` this equals the fork's positional `(1, 10, 0.0, 0.3, top=10, None)`.

### symbol_maps `{type, request_id}`

Answer key `maps`: `{"maps": [{"name": <path>, "sha256": <hex or null>}], "available": [names],
"available_error": <repr or null>, "known_domains": [names], "listing_errors": [str]}`: the lexicon loader's files in
its order (`_iter_symbol_map_paths`, `sha256` of the bytes, `null` when unreadable), the fork's map names
(`_available_symbol_maps()`, later directory wins; sorted), `get_symbol_lexicon().known_domains` (the stems of the
maps that parsed; sorted) and the lexicon's `listing_errors` (R-10, the locations it could not list). The lexicon is
read once at start; the map names are listed per frame (operator decision 2026-11-28, as the fork's per-request
listing): when `_available_symbol_maps()` raises, `available` is `[]` and `available_error` its `repr`. Go caches
the answer under the generation of the worker that gave it (`worker.Pool.CallGeneration`), a failed one marked
failed and refreshed on its next read; the probe pool has at most one worker (`fork_sidecar.probe.workers` ≤ 1,
refused above at config parse), so the pool's generation names it.

### coverage_plan `{type, request_id, symbol_map}`

Answer key `plan`: `{"probes": [{"concept", "queries", "terms"}], "vocabulary_gaps": {surface: [owners]}}` from
`load_symbol_map_probes` / `load_symbol_map_vocabulary_gaps` of the file `_available_symbol_maps()` names (listed
for this frame), `{"unknown": true}`, or `{"read_error": <repr>}` when the listing raised (R-10; the job fails with
that text, never "Unknown symbol_map"). The probes' `queries` are the whole list: the operator cap (`probe_queries(probe,
max_queries)`, `coverage_max_queries`) is applied by Go. `symbol_map` not a string → `boundary` `symbol_map`; a file
that does not parse → `error` (the fork's job ends `error` with that exception).

### ground `{type, request_id, chunks, terms}`

Answer key `ground`: `{"rank", "term", "branch"}` of `ground_rank(chunks, terms)` (Unicode `\w`, `casefold`, single
non-ASCII characters exact). `chunks` not a list of objects → `boundary` `ground_chunks`; `terms` not a list of
strings → `ground_terms`.

### score `{type, request_id, case, chunks}`

Answer key `score`: the row `_score_retrieval(case, _chunk_docs(chunks))`. `case` is exactly
`{question, gold_citations, negatives}`, each citation exactly `{doc, page, region}` (Go projects stored citations
and normalises non-finite values as the fork's `_gold_citations` converts them: a NaN `page` as `null`, a non-finite
`doc`/`region` as its `str()` text; a ±Infinity `page` is answered by Go as the fork's error row without a frame) →
otherwise `boundary` `score_case`; `chunks` not a list of objects → `score_chunks`. A stored case the fork's
`_gold_citations` cannot read travels unprojected so the scorer raises the fork's own exception (`error`, which Go
turns into the evaluation runner's row `{question: str(question or "").strip(), error: str(exc)}`): a truthy
`gold_citations`/`negatives` value that is not a list, or a truthy list item that is not an object (Go sends a finite
value of the same type in place of a non-finite one, and nothing after the first such part). A falsy non-list value
or a falsy item is never sent.

Go refuses before sending (`probe_value`) a frame that is not UTF-8 (a lone surrogate from a stored value: the
worker's frame decoder would end the worker) and a case whose question holds a non-finite number.

## Results (worker → parent)

The query result envelope: `{"type": "result", "request_id", "ok", "rerank_fallback": []}` plus one of `ranks`
(retrieve), `maps`, `plan`, `ground`, `score`, `error` (an exception: `{type, repr, str, code}`), `refused: true`
(the gateway refused a read) or `boundary: <code>`.

Boundary codes by class (wp9_design.md §3.6):
- Output of one retrieval (data-dependent, counted per probe or case): exactly `output_nonfinite`,
  `output_encoding`, `output_type`, `output_limit` (`encode_frame` on the result).
- Every other code is about the request, the delegation or the configuration and is identical for every probe:
  query mode's request validation (`envelope_fields`, `identifier`, `token`, `tenant_ids`, `tenant_order`, `kbs`,
  `kb_*`, `documents`, `*_model_config*`, `vision_*`, `model_endpoint`, `question`, `page`, `size`, `doc_ids`,
  `knn_*`, `rerank_*`, `request_invalid`, …), `legs`, the pure frames' shape codes (`symbol_map`, `ground_chunks`,
  `ground_terms`, `score_case`, `score_chunks`) and the bound request's read denials (`kb_scope`, `kb_field`,
  `object_scope`, `object_key`, `tenant_scope`, `query_unbound`, …). Go fails closed: a code it does not list as an
  output code ends the job.

## Tests

`test_canonical_probe.py`: anywhere, the `legs` reader (W3, W6, W6b), query mode refusing `legs` and the pure frames
(W2, W9), the pure frames' shape refusals, the copy's digests and statements, probe mode in the bootstrap. Lab
runtime: the pure frames against `testdata/probe_compute_goldens.json` (the vendored functions; fixture maps in
`testdata/probe_maps`: same-stem overlay vs later-dir override, an unparsable map; W10-W13, W15), a real
`isolate("probe")`, and a probe worker against `testdata/probe_retrieve_goldens.json`: for coverage, evaluation
without and with domains `{tcm}` over the fake world's text, vision and parent/child datasets, the worker's chunks
and store reads equal the fork's own `_retrieve` (cut from the vendored source) in the same world (W4, W5).
`harness/gen_probe_goldens.py compute|retrieve` prints both files; the tests rerun it and diff.
