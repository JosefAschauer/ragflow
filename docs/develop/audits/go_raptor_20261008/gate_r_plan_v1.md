# Gate R — RAPTOR summaries (plan v1, 2026-10-08)

Research: `raptor_map.md` (file:line anchors), `clustering_churn.md` (measured variance). Standing
rules: L1–L28 (`../../go_lab_rebase_prompt.md`), the Gate V and Gate T records. Operator rules: fork
parity at 100% (L11); the cloud chat model is never called to build ingestion products for tests
(scripted stub only); read-only production evidence is permitted.

## Facts that shape the plan
- Production has never run RAPTOR (0 tasks, 0 points, 0 `raptor_task_id`); `use_raptor: true` is stored
  in 22/25 KBs only because the default template sets it. There is no production oracle.
- The only operator-reachable fork trigger is the dataset-level `POST /datasets/<id>/index?type=raptor`
  (`dataset_api_service.py:1038-1098`): one task, fake doc id `graph_raptor_x`, `doc_ids` = enabled
  documents in creation order. The inline `raptor.do_raptor` path cannot be set through the validated
  API (map §1). Go retired the `/index` routes (`internal/router/router.go:346-348`); the fork frontend
  still calls them (`web/src/hooks/use-dataset-generate.ts:211`, P1).
- Clustering is not reproducible in the fork (F-R-1, measured: ARI 0.25–0.87 between runs for more than
  9 leaves; seeding UMAP makes it 6/6 identical). Layers are composed in completion order (F-R-2).
  Documents with at most 8 leaves never cluster (`small_layer_collapse=8`, `raptor.py:853`): one LLM call,
  one summary.

## Outcome
`POST /datasets/<id>/index?type=raptor` on a fork-profile dataset runs the vendored fork's RAPTOR task
for scope `file`: for each enabled document in the fork's order, the unchanged `RaptorService` reads the
document's stored chunks (fork leaf rule, F-R-3 mirrored), clusters, summarizes with the dataset's chat
model (stub by default), embeds each summary with the dataset's embedding model, and writes one text
point per summary through the Go gateway; Go credits the counts, records progress on a dataset task
the fork's trace and delete routes read, and purge, delete and toggle cover the rows.

## Scope
In: scope `file` and absent (resolved as `get_raptor_scope` resolves it), tree builder `raptor`,
clustering `gmm` and `ahc` (same code path apart from the clusterer), the fork's skip rules
(`should_skip_raptor`), the KB-level trigger, trace and delete-index routes for `type=raptor`.
Refused by name (fail closed, recorded with reasons): scope `dataset` (fake-doc-id rows outside the
doc-id purge, first-document crediting; no production use), tree builder `psi`, `is_tree`/`raptor_tree`
output, the inline `do_raptor` stage (refusal unchanged), `type=graph`/`mindmap` (GraphRAG gate).

## Design

### R1 Trigger and the dataset task (Go)
- Routes `POST|GET|DELETE /api/v1/datasets/:dataset_id/index?type=raptor` with the fork's request and
  response shapes and error texts (pinned against `dataset_api.py:1365-1430` and the service bodies),
  registered only for fork-profile datasets; other datasets keep the current refusal.
- A Go-owned dataset task row (new table `fork_dataset_task`: id, kb_id, type, doc_ids JSON, progress,
  progress_msg, begin_at, finish_at, process_duration) and the KB's existing `raptor_task_id` /
  `raptor_task_finish_at` columns, written as the fork writes them; the "already running" refusal as the
  fork's (`progress not in [-1, 1]`). The ingestor claims dataset tasks from the same NATS stream as
  document tasks under a distinct subject; a worker crash leaves the task re-claimable with the lease
  rules of document tasks.
- The dataset task runs one attempt per document, sequentially in `doc_ids` order, under the
  document's ingestion lock; a document whose ingestion is running is waited for, not skipped (verify
  the fork: it does not check; if the fork reads whatever is stored, mirror that and record it).
- Mirrored side effect: when the KB's `use_raptor` is false the fork writes the default raptor config
  into the KB's `parser_config` before running (`task_handler.py:435-457`). Go writes the same JSON
  (pinned to the vendored literal) through its own KB update, never through the sidecar.

### R2 Seam: a sidecar `raptor` mode (`fork-raptor.v1`)
Index mode is per range and has no view of a document's stored chunks; RAPTOR reads them, so it gets
its own mode, called once per document attempt. The request carries: tenant, kb, doc id, the effective
KB raptor config, the document row fields `should_skip_raptor` reads, `chat_model_config` and
`model_config` (credential-free, the resolvers of Gates T and D; RAPTOR uses the KB's `llm_id` falling
back to the tenant's, `task_handler.py:427`, pinned), the endpoint allowlist, and the gateway address.
The mode runs `RaptorService._run_file_level_raptor` for the one document with named adapters, each
pinned:
- `settings.retriever` / `docStoreConn` over the gateway (the same HTTP connector as index mode):
  `chunk_list` reads the attempt document's points with vectors; the fork's own query and paging run
  unchanged, so the 1024 cap, the position order and the inclusion of the TOC and disabled rows are the
  fork's (F-R-3).
- LLM cache: `get_llm_cache`/`set_llm_cache` patched in `raptor.py`'s namespace **before** its first
  import (it binds them at import, `raptor.py:29-44`), routed to the Gate T Go cache route (scoped
  keys, TTL 24 h, F-T-3 mirrored). Pin: the patched names are the ones `raptor.py` calls.
- Embed cache: `get_embed_cache`/`set_embed_cache` → an in-process dict (cold per attempt). Recorded
  deviation: production's 24 h Redis embed cache can make a rerun reuse vectors; vectors of the same text
  from the same runtime are what the cache would return.
- `has_canceled` → the attempt's cancel probe; `KnowledgebaseService`/`DocumentService` reads →
  request fields; any other ORM access denied (Gate D guards).
- Stale-summary deletes and `_get_raptor_chunk_methods` → a gateway route `raptor/delete` that deletes
  only this document's points with the given `raptor_kwd`/`extra.raptor_method`, executed by Go (no
  filter delete reaches Qdrant from the sidecar).
- `credit_task_chunks(..., "raptor", n, tokens)` → the result's `raptor` block.
- `raptor_graph` row: written as the fork writes it (verify whether the default builder writes it;
  if yes the gateway admits it by shape as below; if not, nothing).

### R3 Gateway admission of summary rows
Per attempt, any number of summary points, each admitted when: `id == xxh64((content + doc_id)
.encode("utf-8", "surrogatepass"))` (the TOC port, `TOCChunkID`); `doc_id`/`kb_id` the attempt's;
`raptor_kwd == "raptor"`; `extra == {"raptor_method": <builder>}`; `raptor_layer_int >= 1`; no
`page_num_int`, `position_int`, `top_int`; `available_int` absent; field set exactly the fork's
(`raptor_service.py` row builder, pinned against recorded bodies); vector names and dimension the text
collection's; and the content, minus the fork's cleaning, equals a chat answer this attempt obtained
through the Go cache route (hit or miss) — the route already sees every request and answer, so Go
records the attempt's answer digests and checks each summary against them. Upper bound: summaries ≤
leaves − 1 + 1 (collapse), else refused. Refusals named on the D-1 path. Ids are journalled before
forwarding; compensation deletes them on failure.

### R4 Counting
The fork credits `len(chunks)` rows and the summed tokens of the summary texts per document, phase
`raptor`, set not added (`credit_task_chunks`). Go applies the `raptor` block after a successful attempt:
`chunk_num`/`token_num` of the document = canonical + TOC + RAPTOR as credited (duplicate summary texts
count twice, one point; pinned and recorded with the map's evidence). Redelivery replaces the phase.

### R5 Lifecycle
- Document purge, reparse and delete delete by `doc_id` (L23/L24/L27): summaries go with them (pinned).
- `DELETE /index?type=raptor`: as the fork's `delete_index` (deletes `raptor` rows of the KB's
  documents; clears `raptor_task_id`), executed by Go; the fork leaves `raptor_tree`/`raptor_graph`
  (map §5.8) — mirrored and recorded.
- Rerun: the fork skips a document that already has summaries of the builder (`raptor_service.py:177-
  189`); mirrored.
- Toggle: trace the fork's status toggle on RAPTOR rows first; mirror it (Go's
  `loadAvailabilityToggleChunkIDs` currently sets every non-compiled row of the document).

### R6 Stub
`chat_stub.py` gains a third request kind keyed on the RAPTOR system prompt, in two modes: `fixture`
(hash-keyed, strict, zero misses; used by the exact acceptance) and `derived` (answers as a pure function
of the request body: a title line and a summary built from a digest; used where membership varies).

## Invariants
L29: RAPTOR runs as fork code in the sidecar `raptor` mode per document under named adapters; scope
`file` only; summaries admitted by id, shape and attempt-answer digest; filter deletes executed by Go;
counts as the fork credits; chat model stub by default.

## Acceptance
1. Unit tier + sidecar tests; every pin mutation-checked; a shared golden `fork-raptor.v1` request and
   result pinned on both sides.
2. Exact oracle (Gate T method), no clustering: a document with 2–8 leaves (Docling, DeepDOC), fixture
   stub, fork on throwaway stores versus the lab through the real Go route; payloads equal except
   timestamps; vectors compared by tolerance after a text-embedding bitwise calibration on the shared
   runtime (alone, repeated, batched as the fork batches: one text).
3. Clustered documents (about 30 and 120 leaves), derived stub: no exact compare (F-R-1/F-R-2). The
   same invariant checker runs on the fork's output and on the lab's: every summary's source cover ⊆ the
   leaves, layers non-increasing in size, top layer one row, id recompute, content equals a recorded
   answer, counts equal the credited block, summary vectors equal the runtime's embedding of the stored
   text. The checker must pass on the fork's own output first.
4. Failure matrix with the stub: chat error per call up to and past `RAPTOR_MAX_ERRORS`, embedding
   failure, cancel mid-layer, no leaves, more than 1024 leaves, a TOC chunk among leaves, a disabled
   document (excluded from `doc_ids`).
5. Gateway refusals: forged id, wrong `raptor_kwd`, positions present, a foreign document, an answer
   digest not seen, too many summaries, a sidecar filter delete.
6. Lifecycle live: rerun (skip), delete-index, document delete, toggle, task crash and re-claim.
7. Non-use of the cloud: forwarder not running, setting `stub`, stub transcripts cover every call.
8. Review: gpt-6.1-sol on this plan, then on each slice diff.

## Operator decisions
- Fork fixes F-R-1 (seed UMAP with `random_seed`) and F-R-2 (append in cluster order) belong in
  production (`fork_defects_for_production.md`). If applied there, the lab re-vendors them (L1/L13, as
  invariant 170) and acceptance 3 becomes an exact oracle. Gate R does not wait for it.
- Production never ran RAPTOR; the gate implements it for parity (L11). Say if it should stay refused
  instead.
