# Gate T — TOC extraction (plan v2, 2026-10-07)

Supersedes v1 after gpt-6.1-sol review (`review_gate_t_plan_v1.md`: DO NOT SHIP, 19 findings,
verified). Research: `toc_map.md` (lines 39, 49, 63-64 corrected by this plan, see "Map
corrections"). Authority: L11 (fork parity, sidecar-first) and L4 (fork rows reach Qdrant only
through the sidecar's index mode) already put the fork's non-vision text path in the sidecar
(Gate D); TOC is part of that path (review 19). Operator (2026-10-07): the cloud chat model may be
wired but must never be called to build TOC for tests; it may later serve query-time tests.

## Outcome

A naive-parser document in a fork-profile dataset with `toc_extraction` on ingests as the vendored
fork does: per fork task (range), its chunks, then that task's one TOC chunk built by the unchanged
`TaskHandler._build_toc` with the tenant's chat model, written through the Go gateway, counted
(+1 chunk, 0 tokens), and covered by purge, rerun, delete and toggle exactly as the fork does.

## Scope

In: PDFs, `parser_id` exactly `naive` (case-insensitive, the fork's predicate at
`task_handler.py:1001`); `general` with `toc_extraction` gets the fork's page-size effect and no
TOC chunk (pinned, review 2). With vision: admitted (review 12, see T4). Still refused: RAPTOR,
GraphRAG, figure description, LLM extras, artifact enrichment, visual graph, parent chunks,
structure compile. `toc_enhance` (read side) belongs to the query-seam gate.

## Design

### T1 Plan: ranges as the fork queues them
`toc_extraction` sets the task page size to the maximum (`task_service.py:642`) but the fork still
creates one task per `parser_config.pages` entry, each with its own TOC chunk (review 1). Plan mode
emits exactly `queue_tasks`' ranges (pinned against the vendored function for: no pages, one pages
entry, several entries) and a per-document TOC flag from the exact predicate. Each range attempt may
admit one TOC point.

### T2 Seam: the fork's TOC step inside index mode
Index mode mirrors the refactored handler: start `_build_toc` on the same mutated `chunks` after
embedding (`task_handler.py:1002-1004`), await it after the text insert and the vision step
(`:1061-1066`), insert via the vendored `post_processor.insert_toc_chunk`. Named adapters (pinned):
- `resolve_model_config` and `LLMBundle` patched in `task_handler`'s namespace (review 17), returning
  the request's credential-free `chat_model_config` with the key read from a separate secret file
  `/run/secrets/chat-model-api-key` (never the embedding/vision key file, review 15); other lookups
  refused;
- LLM cache: `rag.graphrag.utils.get_llm_cache`/`set_llm_cache` patched by name to an in-process dict
  returning `str` (review 13). Recorded deviation: production's 24 h Redis cache makes a rerun within
  a day reuse responses; the lab starts cold each attempt. The oracle flushes its Redis per recording.
- `DocumentService.increment_chunk_num(doc, kb, 0, 1, 0)` in `insert_toc_chunk` → an adapter that
  records "+1 chunk, 0 tokens" in the index result (review 3, 6); Go applies it only when the TOC
  insert succeeded.
- the tokenizer's title-filter call is pinned under `isolate()` (review clean-list).
- endpoints: the chat api_base host:port joins the allowlist only when `chat_model_config` is present.

### T3 Request, models and the stub-by-default gate
Index request gains `chat_model_config` (null without TOC; strict fields, no id, no key). Go
resolves the tenant's `llm_id` mirroring the fork's resolver, including legacy-ref refusal and the
chat→image2text fallback (`tenant_model_service.py:549-555`), pinned (review 16). A lab setting
`fork_sidecar.chat_model: stub|cloud` (default `stub`) decides the endpoint: `stub` sends the
configured local stub's api_base; `cloud` requires an explicit operator change (review 16). The
shared golden request gains a TOC variant pinned on both sides.

### T4 Gateway admission of the TOC point
The fork copies `docs[-1]` after a stable sort by (page, top) — payload and all vectors — and
overrides five fields (`id`, `toc_kwd`, `content_with_weight`, `available_int`, `page_num_int`)
(`task_handler.py:1283-1340`; review 5). The gateway therefore keeps the payload and vectors of each
admitted point of the attempt, ports the sort, and admits exactly one TOC point per attempt when:
its id recomputes as `xxh64((content + doc_id).encode("utf-8", "surrogatepass"))` (port pinned
against fork ids, incl. a lone-surrogate title); `toc_kwd == "toc"`, `available_int == 0`,
`page_num_int == [100000000]`; every other field and every vector equals the sorted last row's,
except `source_region_provenance`, which may be present or absent (the fork's own race with the
vision step, `task_executor.py:1239-1240`; review 12; recorded as fork defect F-T-2); the content's
entries carry `ids` ⊆ the attempt's canonical ids or no `ids`. Refusals named (D-1 path).

### T5 Checkpoint
The vendored `insert_toc_chunk` overwrites the task's `chunk_ids` checkpoint with the TOC id; P1
later added invariant 170 (`append_task_chunk_ids`, `credit_task_chunks`, `Task.chunk_credit`,
`task_handler` changes) (review 4). Gate T keeps the vendored behaviour (the oracle is the vendored
fork, and Go's purge does not read `chunk_ids`), records it as vendor lag, and opens a separate
vendor-refresh gate that re-vendors P1's lifecycle set under L1/L13 with its own oracle.

### T6 Cloud egress: wired, not running
The cloud chat endpoint is https (review 10): a raw TCP forwarder keeps TLS end to end when the
sidecar resolves the cloud hostname to the forwarder (container `extra_hosts`), so SNI and the
certificate match. The forwarder service is defined under a compose profile that is not started;
L14 probes are written for it and run only when the operator starts it (review 11). Acceptance
proves non-use by: the forwarder not running, the setting `stub`, and stub transcripts covering
every call.

### T7 Lifecycle
TOC is a text point of the document: purge (L24/L27), rerun and delete cover it (pinned). Toggle:
the fork's status toggle sets `available_int` on every non-compiled row of the document, so disable
then enable leaves the TOC row at 1 (`document_api_service.py:198-206`; Go's
`loadAvailabilityToggleChunkIDs` does the same) — mirrored and pinned 0 → 0 → 1, recorded as fork
defect F-T-1 (review 8).

## Failure semantics (review 7)
`gen_toc_from_text` catches every batch exception (`generator.py:1954-1967`): failed batches are
dropped; all failing → no TOC chunk, task succeeds. Only the level-assignment call (`:2037`) fails
the task. Pinned as such; Go cleans up a failed attempt as for any index failure.

## Invariants
L28: TOC runs as fork code in index mode with named adapters; ranges as `queue_tasks`; one
id-verified TOC point per range attempt, copied from the sorted last row; +1 chunk/0 tokens on
success; chat model stub by default, cloud only by explicit setting; F-T-1 toggle mirrored.

## Acceptance
1. Unit tier + sidecar tests; every pin mutation-checked; golden request (TOC variant) both sides.
2. Oracle replay (Gate V method). The oracle seeds chat model rows and the tenant `llm_id` with the
   same `max_tokens` as the lab (review 9) and points at the same local stub chat server. Stub
   responses are keyed by request hash; the fixtures are rendered from the recorded canonical chunks
   (the fork's own prompt builders), with titles/levels shaped like production O1's TOC. Both sides
   produce transcripts; every request must hit a fixture, zero misses (review 14). Runs: O1 Docling
   whole document (production config, TOC on); a two-range document (two TOC points); one TOC+vision
   range (compared exactly except `source_region_provenance` on the TOC point, F-T-2).
3. Failure modes with the stub: one batch failing (TOC without that batch, success), all batches
   failing (no TOC, success), level call failing (task fails, Go cleans up).
4. Gateway refusals (forged id, second TOC point, `available_int` 1, foreign ids, a field differing
   from the last row) pinned and named in the task log.
5. Lifecycle live with the stub: rerun, delete, toggle 0 → 0 → 1.
6. Non-use of the cloud: forwarder not running, setting `stub`, transcripts complete.
7. Review: gpt-6.1-sol on this plan, then on the diff.

## Map corrections (toc_map.md)
- line 39: a failed batch is dropped, not fatal; only the level call fails the task.
- line 49: the TOC row's `text_lexical` equals the copied row's (content is not a lexical source).
- lines 63-64: toggle re-enables the TOC row (F-T-1).
