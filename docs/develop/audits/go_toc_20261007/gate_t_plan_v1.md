# Gate T — TOC extraction (plan v1, 2026-10-07)

Research: `toc_map.md` (file:line anchors). Standing rules: L1–L27, AGENTS.md, the Gate V record
(`../go_vision_points_20261007/`). Operator decision (2026-10-07): the lab may get a cloud
chat-model route like production's, but it must not be called to build a TOC (or RAPTOR, …) for
testing; LLM stages are accepted with scripted responses from a local stub.

## Outcome

A document in a fork-profile dataset with `toc_extraction` on (naive parser) ingests as the fork
does: its text chunks, then exactly one TOC chunk (`toc_kwd="toc"`, `available_int=0`,
`page_num_int=[100000000]`, content the JSON `{level,title,ids}` list) built by the vendored fork's
`TaskHandler._build_toc` with the tenant's chat model, written through the Go gateway; counts
include the TOC chunk; purge, rerun, delete and toggle cover it.

## Scope

In: naive/general parser, PDFs (the only admitted plan shape), with or without vision (TOC runs
after vision in the fork). Still refused: RAPTOR, GraphRAG, figure description, LLM extras,
artifact enrichment, visual graph, parent chunks, structure compile. `toc_enhance` (the read side)
belongs to the query-seam gate.

## Design

### T1 Plan: TOC forces one range
The fork queues a TOC document as one whole-document task (`task_service.py:642`). Plan mode stops
refusing `toc` for the admitted scope and emits a TOC flag; the plan with TOC has exactly one range
covering the document (pinned). With vision on, the existing `MaxVisionRangePages` bound applies to
that single range; a longer document is refused by name.

### T2 Seam: the fork's TOC step inside index mode, unchanged
Index mode mirrors the refactored handler (`task_handler.py:1002-1004, 1061-1066, 1283-1340`,
`post_processor.py:121-157`): start `_build_toc` on the same mutated `chunks` after embedding,
await it after the text insert and the vision step, then insert the one TOC chunk through the same
gateway. Adapters, each named and pinned:
- chat model: `resolve_model_config`/`LLMBundle` for the tenant chat model return the request's
  credential-free `chat_model_config` plus the key from a lab secret file (as the vision adapter
  does); any other lookup refused; usage accounting never reaches SQL;
- `gen_json` cache: Redis is denied; an in-process dict scoped to the request (same semantics as a
  cold cache, never a silent no-op), pinned;
- endpoints: the chat model's host:port joins the sidecar allowlist only when a chat config is
  present.

### T3 Request and models
Index request gains `chat_model_config` (null when the range has no TOC; strict field set, no id,
no key), resolved in Go from the tenant's `llm_id` through the provider-instance tables (mirroring
the fork's resolver, like the vision resolver). The shared golden request
(`vision_sidecar/testdata/`) gains a TOC variant pinned on both sides.

### T4 Gateway admission of the TOC chunk
The TOC id is `xxh64(content + doc_id)` and depends on the LLM text, so it is not in the canonical
set. The gateway admits exactly one extra point per TOC attempt when: its id recomputes from its own
`content_with_weight` and the attempt's doc id (port of the fork's expression, pinned against fork
ids); `toc_kwd == "toc"`, `available_int == 0`, `page_num_int == [100000000]`; `doc_id`/`kb_id` are
the attempt's; every `ids` entry in the content is a canonical chunk id of this attempt; the
inherited fields (`docnm_kwd`, `title_tks`, …) equal the canonical rows'; vectors as the text
collection's. A second TOC point, a forged id, `available_int` 1 or foreign ids are refused with
named reasons (D-1 path).

### T5 Checkpoint and counts
The vendored `post_processor.py`/`chunk_service.py` lack P1's invariant 170
(`append_task_chunk_ids`, `credit_task_chunks`): the TOC insert overwrites the task's `chunk_ids`
checkpoint. Refresh those vendored files from P1 (manifest provenance updated), or have the gateway
checkpoint route append for the TOC insert; decide in review, pin either way. Counts: the document's
`chunk_num`/`token_num` include the TOC chunk as production's O1 does (44 incl. TOC); Go's count
application learns the extra row (L16/L19 updated).

### T6 Egress (wired, unused)
A lab egress forwarder for the cloud chat model production uses, single destination, own network,
key in a lab secret; L14 probes repeated for the new destination. Never pointed at by an acceptance
run (operator rule).

### T7 Lifecycle
The TOC chunk is a text point of the document: the existing purge (L24/L27), rerun, delete and
toggle cover it; pins prove it (one TOC point removed with the document, toggle leaves its
`available_int` 0 as the fork does — verify the fork's toggle behaviour for `toc_kwd` rows first).

## Invariants
L28: TOC runs as fork code in index mode with named adapters; one range per TOC document; the
gateway admits exactly one id-verified TOC point; counts include it; chat egress wired, never used
for tests.

## Acceptance
1. Unit tier + sidecar tests; every pin mutation-checked; golden request pinned both sides.
2. Oracle replay (Gate V method) with a local stub chat server serving scripted responses keyed by
   the request (prompt hash), used by both the unadapted fork on throwaway stores and the lab replay:
   O1 Docling (whole document, production config incl. `toc_extraction`) → chunks, TOC point and
   objects exactly equal. Scripted responses: titles/levels derived from production O1's TOC chunk
   (realistic shape); the comparison is lab vs fork, not vs production (production's O1 ran pre-fork
   code).
3. Stub failure modes: batch error aborts the task (fork) and Go cleans up; `[]` → no TOC chunk,
   success.
4. Gateway refusals live-checked via a forged TOC point (unit tier) and named in the task log.
5. Lifecycle live (rerun, delete, toggle) with the stub.
6. No call reaches the cloud chat model (egress forwarder logs show zero connections during
   acceptance).
7. Review: gpt-6.1-sol on this plan, then on the diff.

## Operator decision recorded
Cloud chat egress: wire, never use to build ingestion products for testing (2026-10-07); the same
route may later serve query-time tests (vision grounding, chat) in their gates.
