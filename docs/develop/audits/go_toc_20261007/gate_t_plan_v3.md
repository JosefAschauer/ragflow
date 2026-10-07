# Gate T — TOC extraction (plan v3.1, 2026-10-07)

v3 = v2 plus the amendments at the end, which supersede v2 where they differ (round-2 review:
SHIP WITH FIXES except finding 27; operator 2026-10-07: close both parity gaps now).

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
   from every admitted canonical row) pinned and named in the task log.
5. Lifecycle live with the stub: rerun, delete, toggle 0 → 0 → 1.
6. Non-use of the cloud: forwarder not running, setting `stub`, transcripts complete.
7. Review: gpt-6.1-sol on this plan, then on the diff.

## Map corrections (toc_map.md)
- line 39: a failed batch is dropped, not fatal; only the level call fails the task.
- line 49: the TOC row's `text_lexical` equals the copied row's (content is not a lexical source).
- lines 63-64: toggle re-enables the TOC row (F-T-1).

## Amendments (v3)

### A1 Re-vendor P1 invariant 170 (operator 2026-10-07, closes finding 4/27b)
Research: `revendor_inv170_map.md`. Invariant 170 is P1 commit `2d3c63ea4`, the only commit between
the vendored head `3ce39fb67` and P1 HEAD (all 1231 manifest files re-hashed: 0 mismatches). Its 14
vendorable files (9 code, 5 tests incl. 2 new) are re-vendored together from committed blobs
(`git show 2d3c63ea4:<path>`, never the P1 working tree), manifest regenerated (1233 entries,
`source_head` 2d3c63ea4). Recorded as an explicit operator exception to L1 and the project
CLAUDE.md "never re-copy" rule, scoped to this commit. Consequences handled in the same slice:
- plan mode: `canonical_plan.py` accepts the new `reset_chunk_counts` doc update and mirrors the new
  zero-range branch ("Nothing to parse") in Go's document state;
- adapters: scoped `TaskService.get_by_id` (reads the task's recorded `chunk_ids` through a new
  scoped gateway `GET /task/chunk_ids`; the PUT stays replace, the fork writes the merged string)
  and `credit_task_chunks` (records the credited chunk/token deltas in the index result; replaces the
  planned `increment_chunk_num` adapter); Go needs no `chunk_credit` column (it applies absolute
  counts) — pinned;
- provenance pins (`source_head`, manifest sha in Go tests and replay fixtures) updated;
- regression: Gate D index trial and plan acceptance repeated (the main-insert checkpoint is now
  de-duplicated), one Gate V oracle-replay smoke (vision path untouched).

### A2 LLM cache in Go (closes finding 13/27a)
A Go-owned cache on Kvrocks, byte-compatible with the fork's: key
`xxh64(str(llm_name)+str(system)+str(user_prompt)+str(gen_conf))` (16 hex, lab prefix `forkllm:`),
value the raw answer string, TTL 86400 s set by Go, shared across tenants as in production. Gateway
routes `GET`/`PUT /llm_cache?key=` (key `^[0-9a-f]{16}$`, value size capped); the sidecar's
`get_llm_cache`/`set_llm_cache` adapters call them. Error answers are cached exactly as the fork does
(fork defect F-T-3, recorded, not fixed in the lab). Acceptance runs flush `forkllm:*` before each
recording; a rerun test proves the second run reuses the cached answers (no stub calls).

### A3 Round-2 fixes folded in
- Failure semantics (24): a model error returns `**ERROR**` text, cached; any chat failure → no TOC,
  task succeeds. Only an escaping exception (unresolvable chat model, denied side effect, the empty
  `page_num_int` sort `IndexError` (30), the suspected deepcopy race (32)) fails the task. Acceptance 3
  rewritten: stub HTTP 500 on a batch / on the levels call → no TOC, success; unresolvable chat model
  → mirrors the fork (fails after insert and vision) (33). **Superseded by v3.3: Go fails the
  document before the ledger instead (recorded deviation).**
- Result contract (23): the index result gains a separate `toc` field (the TOC id and the credited
  deltas) checked against the TOC id the gateway admitted; `chunk_count` stays the canonical count;
  doc/KB counters checked live.
- Retried upserts (28): one distinct TOC id per attempt; byte-identical re-upserts of it admitted.
- Provenance (20): `source_region_provenance` on the TOC point, when present, must have the fork's
  shape and equal the source row's vision-step value; compared in the oracle when both sides carry it.
- Gateway state (29): superseded by the T-b review fixes: the gateway keeps one digest per admitted canonical row and admits a TOC point equal to any of them; acceptance 4 reads "a field differing from every admitted canonical row".
- Cloud path (21, 22): `_model_endpoint` accepts https with port 443 default; the audit hook admits
  `/run/secrets/chat-model-api-key`; both pinned, still unused.
- Stub oracle (25): key = sha256 of the canonicalised actual request body; transcripts must show
  equal request-hash multisets on both sides, the levels call present, the expected TOC entries; the
  same `LLM_MAX_RETRIES`, `LLM_BASE_DELAY`, `LLM_TIMEOUT_SECONDS` on lab and oracle; cache flushed.
- Topology (26, 31): L14 amended with L28 for the stub destination and the (not started) cloud
  forwarder; the acceptance topology probed; the cloud hostname mapping uses a static forwarder IP and
  is recorded as also affecting the ingestor (the sidecar is its child, L22).
- Index mode re-decides the TOC predicate itself (34); chat timeout/retry bounds are the fork's env
  settings, pinned equal on both sides (35, round-1 18).
- toc_map.md lines 43 and 86 corrected (36).

### A4 Order of work
1 re-vendor + plan repair + pins (A1); 2 regression runs (Gate D trial, plan, Gate V smoke);
3 LLM cache route (A2); 4 TOC seam, gateway admission, result contract (T2–T5, A3); 5 lifecycle and
toggle (T7); 6 stub oracle and acceptance; reviews per slice.

## Amendments (v3.1; round-3 review: A1 cleared, A2 blocked by finding 37)

### A2' LLM cache route, scoped (replaces A2's route; findings 37, 40, 41)
- The sidecar never names a key. Its cache adapters send the inputs `(llm_name, system, user,
  str(gen_conf))` exactly as the fork's `get_llm_cache`/`set_llm_cache` receive them; Go recomputes
  `xxh64(llm_name + system + user + gen_conf)` (seed 0, UTF-8, 16 hex — the fork's derivation, pinned
  against fork-computed keys) and requires `llm_name` to equal the attempt's `chat_model_config`
  model. Only attempts that carry `chat_model_config` may use the route.
- GET returns the cached string or a miss. PUT is admitted only for a key that missed on GET in the
  same attempt, under the attempt's mutation fence, with a size cap; an over-cap value is a silent
  non-write (as a failed Redis set in the fork). **Superseded by v3.3: no model-derived cap, and an
  oversize answer is a counted error, not a silent non-write.** The store stays shared across tenants as in
  production (reads of other tenants' entries are the fork's behaviour; writes are limited to this
  attempt's own misses). Tenant scoping would change parity and is not done.
- Namespaces by chat mode: `forkllm:stub:` and `forkllm:cloud:` (finding 41), so stub answers never
  serve a cloud run; TTL 86400 s set by Go on every write.
- Adapter failure semantics mirror the fork's swallowed Redis errors (finding 40): `get` failures
  return None, `set` failures return False, both logged and counted in the index result; the
  vendored `get_llm_cache`/`set_llm_cache` code runs unchanged with a patched `REDIS_CONN` object in
  `rag.graphrag.utils` that speaks to the route.
- Pins: key derivation vs fork keys (incl. non-ASCII and dict-ordered gen_conf), PUT refused without
  a prior miss, PUT refused for another model name, mode namespaces, TTL, failure semantics.

### A3' Corrections to A3
- Failure matrix restored (finding 38): with several batches, a failed batch is dropped and the TOC is
  built from the others (partial TOC, success); all batches failing → no TOC, success; the levels
  call failing → no TOC, success (`**ERROR**` text); only an escaping exception fails the task.
  Acceptance pins a mixed success/failure run.
- Provenance (finding 39): `source_region_provenance` on the TOC point, when present, must have the
  fork's shape; it is compared with a vision point only when an ordinary region unit with the same
  positions exists (native-prose chunks get none).
- Remaining partial items (21, 25, 30, 31, 34, 35, 36) are implementation details listed in the
  round-3 review and are carried as checklist items of their slices.

## Amendments (v3.2; round-4 review: SHIP WITH FIXES, no further plan round)
- Finding 47 (replaces A2' "patched REDIS_CONN"): the seam replaces
  `rag.graphrag.utils.get_llm_cache` and `set_llm_cache` with adapters of the same signature,
  installed in `load_index_modules` (`gen_json` imports both names at call time,
  `generator.py:1460`); `REDIS_CONN` is not touched (the embed and tag caches keep it). The adapters
  send the inputs; `set` returns None like the fork's.
- Finding 48: absent or empty (`""`) stored values are a miss, as the fork's `if not bin`.
- Finding 49: the adapter encodes the inputs and the value strictly as UTF-8 first and lets an
  encode error propagate (the fork's behaviour before Redis is reached); only transport and gateway
  errors are swallowed (logged, counted). Bytes travel in the request body, not a query string.
  Pinned with a lone surrogate.
- Finding 50: ~~the value cap is derived from the chat model's `max_tokens`~~ (superseded by v3.3);
  acceptance runs assert a cache-error count of 0.
- Finding 51: the seam patches `resolve_model_config` for chat to return Go's config; the model name
  used for the key is pinned through that path and against the fork's resolution for the oracle
  tenant.

## Amendments (v3.3; slice T-a review fixes, findings 1-9 of `review_slice_ta.md`)
- Cache bounds (findings 1, 2): the lab never declines a cache write the fork would make. The four
  inputs together are bounded by the index request cap (the fork hashes the raw prompts, which come
  from the document the request carries); the stored answer only by the gateway's transport limit
  (64 MiB). The `32 B/token + 1 KiB` formula is dropped. An answer beyond the transport limit is a
  `413`, counted and logged, never a silent non-write.
- Adapter counts (finding 3): a `PUT` reply whose `stored` is not `true`, and any non-200, counts in
  `cache_errors`.
- Request strings (finding 4): Go's `validChatField` follows the sidecar's rule: ref non-empty up to
  512 characters, names non-empty of any content, `profile` and `runtime_model_name` any string up
  to 512 characters (empty allowed). The resolver fixture covers the empty profile, padded names and
  runtime names.
- `cache_errors` has a consumer (finding 5): Go logs it with the range's task id and the document id
  when above 0 and writes it (always for a TOC range, so a clean run reads 0) with the gateway's cache
  refusal counts into the range's `index` progress event text.
- Chat mode in the request (finding 6): `chat_model_config.mode` is `stub` or `cloud`. The sidecar
  never reads the chat key in stub mode and requires a non-empty key file in cloud mode
  (`chat_model_key`, before any work). Go refuses a cloud-mode TOC document before the ledger when the
  key file in its own container (L22) is absent or empty.
- Catalog (finding 7): `max_tokens` falls back to the vendored `llm_factories.json` (the file the fork
  loads as `FACTORY_LLM_INFOS`), read from `<sidecar dir>/vendor/conf/` and checked against the
  manifest's recorded size and sha256, matched by the provider as the reference spells it
  (case-sensitive), 8192 for an unlisted model; a catalog entry of 0 is refused. The chat and the
  vision resolver share it.
- **Recorded deviation (finding 8):** an unresolvable chat model fails the document before the ledger,
  before any work (plan, canonical, embedding, insert, vision). The fork fails after the insert and the
  vision step; the lab chooses the early failure to avoid wasted work. Go cleans up a failed attempt
  either way. Acceptance 3 therefore expects a failed task with an empty ledger, not a failure after
  insert.
- Cache refusals (finding 9): counted by reason apart from the attempt's first refusal, so a later
  TOC-point or other refusal is the one the task reports; a wrong model name from the sidecar is its
  own reason (`model_name`).
