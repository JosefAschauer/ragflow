# Production readiness plan: Go lab replaces production (2026-11-07, v2 after review r1)

v2 folds in `review_readiness_plan_r1.md` F1-F13: memory/skill spaces and every DocEngine caller in WP1, custom
pipelines and `paper` in WP6, API completion options in WP4, fork community reports in WP2, R10 unconditional, SQL
retrieval as its own WP with an operator decision, detached generation unconditional, both structure guards, the tag
freeze gated on every required WP, two co-critical chains, an upstream-merge WP, the growth allowance in every scenario.

Inputs: `status_A1..A5.md` (about 430 rows), `prod_usage_census.md`, `velocity.md`, handover R71, register RC-100..123,
ledger phase checklist (`go_migration_execution.md:1226-1235`), two read-only code lookups of 2026-11-07 (upstream compile
pipelines on the Qdrant engine; upstream chat/agent/search entries on fork datasets). Doc only; nothing was run or changed.
"Derived" numbers come from those files; "judgment" numbers are marked J.

## 1. Scope rule (operator corrections 2026-11-07 folded in)

1. Every capability upstream Go v1.0 (this repo) has must be in the build and work on fork-profile datasets at least as
   upstream delivers it. Mindmap, wiki, GraphRAG, RAPTOR, `use_kg`, reasoning, TTS, agent canvases, search apps and API chat
   sessions are required even though production never used them (they are new).
2. Every fork feature in `fork_parity_inventory.md` is required unless its row is N/A (prod-data-only, process rule, or
   superseded by an upstream equivalent, as A1-A5 recorded).
3. The census orders the work; it never drops scope.
4. Graph builds (GraphRAG, RAPTOR, VG entity alignment against a KG) with paid public LLMs are out for now: no such run in
   this plan and no acceptance step depends on one. The code is verified with scripted LLM responses (lab rule) or a local
   model (VLLM Qwen3 is registered in production).
5. Interpretation notes (v2):
   - Upstream "GraphRAG" is the structure-compile variant (`internal/common/types.go:219-224` maps `graph`/`knowledge_graph`
     to it) and has no Go producer of `community_report`/`ty2ents` rows. Community reports are a fork feature
     (`vendor/rag/graphrag/general/index.py:2046-2060`, read by `search.py:309-328` for `use_kg`), so under rule 2 WP2
     builds the producer and WP4 lifts the `use_kg` read. The fork's GraphRAG hardening rows (A1 60-62, 75, 77, 77b) are
     in scope, ordered last in WP2.
   - `sql` retrieval (`field_map`): Qdrant has no SQL engine, the fork on Qdrant refuses it too (`qdrant_conn.py:2000-2001`),
     and upstream serves it only on ES/Infinity (`engine/elasticsearch/sql.go:89-105`). The capability is lost because the
     lab chose Qdrant. Rule 2 keeps it: WP16 sizes the smallest design that delivers it; the alternative is an explicit
     operator scope exception (decision 10).
   - R10 (legacy `tenant_vision_retrieval_id` models, sparse modes/models other than SPLADE) is refused at runtime for any
     dataset that selects those settings (`canonical_plan.py:354-365`), so it is in scope unconditionally (WP6).

Out of scope therefore: only N/A rows, paid public-LLM graph runs, production data conversion (Phase 7, dropped).

## 2. Work packages

Sizes: S 0.25, M 1.25, L 3.5, XL 7 agent-days (midpoints), summed per WP then reduced where rows share work (J). Review
route: sol unless named; astra = one narrow pass on the diff. Row refs: A1-A5 file + row.

| WP | Rows covered | What | Days | Depends on | Review |
|---|---|---|---|---|---|
| **WP0 In-flight** | A5 5a, G2, R4; A4 2b-1d; register RC-119/120/121 | §4 VG acceptance + unit 8; merge the five reviewed branches (ingestor stopped), build-rc3, LLD/help checks, deploy, smoke/log scan; RC-119 lab data repair; late-write fix implement + review; P5 run 2 (about 35 h wall) and RC-57 settle | 4.5 | TCM build end | sol (late-write: astra narrow, lock order) |
| **WP1 Engine write/read layer** | A2 168; A4 2d-5; A1 52 (storage half); review F1, F2, F9; the engine-operation table from the 2026-11-07 lookup (reproduced in WP1's enumeration) | First deliverable: a CodeGraph `impact` enumeration of every `DocEngine` caller (`CreateChunkStore`, `InsertChunks`, `Search`, `DeleteChunks`, `UpdateChunks`), dataset and non-dataset, reviewed before design. Then: Go-initiated text rows on Qdrant through a sidecar "derive" mode (text_lexical + dense) behind the validating gateway so Go stays the applier; `CreateChunkStore`/`InsertChunks`/`IndexDocument` for fork-profile datasets **and for the non-dataset indexes** (memory message store `memory_message_service.go:385-394`, skill-space index `skill_indexer.go:934`, dataset-navigation builder `nlp/datasetnav.go:879,933,958,1331`); generic payload filters (match, IN, must_not, is_empty, `or`) and match-expression shapes for `Search`/`DeleteChunks`/scroll (memory `memory.go:1342,1622`, wikisearch `wikisearch/engine_service.go:54,104`, skill search `handler/skill_search.go:192-202`); payload-merge `UpdateChunks`; multi-collection fan-out; `q_<n>_vec` projection; hybrid dense + lexical; both structure guards (`knowledge_compile/writer.go:182-194` and `service/dataset_structure_graph.go:670-678,986`) plus an API read-back pin; fork-retrieval exclusion aligned with `type_kwd` vs `knowledge_graph_kwd` (`forkquery/shapes.go:246-248`); purge of Go-owned rows on document/dataset/tenant delete; memory and skill-space acceptance cells | 14.5 (enumeration 0.5, dataset rows 10, non-dataset collections + match shapes 2.5, second guard + read-back 0.5, memory/skills cells 1; J) | WP0 deployed | **astra** (wire + fence) |
| **WP2 Compile pipelines on fork datasets** | A1 52-54, 60-62, 75, 76z, 77, 77b; A2 113; A3 L212, L214, L235, L280; A4 2b-1a, 2b-1b, 2c-B4, 2c-B5; A5 5b-5d, R1, R2, R11; review F5 | Compile trigger for fork documents (`ingestion_service.go:1288-1293` early return); lift `raptor`/`structure_compile` plan refusals (`canonical_plan.py:400-410`, `runner.go:276`); structure/GraphRAG merge, RAPTOR tree on fork-run chunks, mindmap, wiki, compile templates through WP1; **fork community reports**: the `CommunityReportsExtractor` producer (`vendor/rag/graphrag/general/index.py:2046-2060`) run as a sidecar mode after the structure merge, rows stored through WP1, read by `use_kg` (`search.py:309-328`, lifted in WP4); KG GET empty-graph and DELETE routes; durable pause for dataset-level tasks; scripted-LLM pins and one local-model (or stub) build per kind; then the fork GraphRAG hardening rows (bounded extraction, outage recovery, stop marker, durable cancel, perf guard) | 20 (trigger+routes 2, structure 2.5, RAPTOR 3.5, mindmap 1, wiki 2, compile 2.5, community reports 3.5, fork extras 3; J) | WP1 | sol; astra narrow on lease/fence |
| **WP3 Fork-retrieval adapter** | A5 R13, R13b; A4 2d-1; A2 164(b); mindmap on chat/search; Ask, search completions, dify, dataset navigation | One Go adapter over `forkquery/route.Shell.Serve` returning `runtime.RetrievalChunk`; agent `retrieval_nlp`/`dataset_navigation`, `ChunkService.RetrievalTest` (Ask, searches, both mindmaps), `/datasets/search` and the web retrieval test delegate to it; one agent and one search-app acceptance cell (scripted LLM) | 5 | none (parallel with WP1) | **astra** narrow (chunk wire shape) |
| **WP4 Chat lifts + https egress** | A1 45, 24, 76y, 51 (harvest); A3 L244; A5 R14; `forkRefusals` list (`chat_fork.go:325-346`); review F4, F8 | Lift the named refusals: cross_languages, tts, keyword, reasoning, web_search (provider seam), toc_enhance, tag_kb_ids, attachments, meta_data_filter auto/semi_auto, vision_rerank, visual_graph_harvest, use_kg incl. community retrieval (after WP2), **and the API completion options** `store_history_messages=false`, `pass_all_history_messages`, per-request `llm_id` (`chat_fork.go:339-346`; upstream `handler/chat_session.go:168,175,267`); the vendored `dialog_service` already implements most of them, so each lift is refusal removal + egress/model transport + pin. https endpoints at query time (OpenRouter, x.ai, HF router, DashScope per census) via a named-host TLS allow-list or one forwarder per host. **Detached generation (inv 24) and partial-answer persist on silence cut (76y) are implemented unconditionally** (the fork persists in a detached task; `chat_fork_stream.go:108-122,185`) | 16 (20 summed, shared mechanics; J) | WP2 for use_kg only | sol; **astra** narrow on the egress allow-list and the detached-persist path |
| **WP5 API chat surfaces + rf-chat** | A4 2c-B1, 2d-2d, 2b-6a/b; A1 38; A5 L489 L3, L525, G8 | `POST /chats/:id/completions` alias; session `user_id` for API/beta-token callers; `/openai/:chat_id/...`, `/chatbots/...`, channel routes to `forkRoute` instead of `ErrForkChat`; AIMLAPI device grant; stand up `rf-chat-go` against the lab API; recorded rf-chat session (list, create, stream, reload, citation click, reconnect) | 6 | none | sol; **astra** narrow on the `user_id` trust boundary |
| **WP6 Parser branches, custom pipelines, parse-time model transport** | A5 R5, R6, R7, R7b, R8, R10, R10b; A1 7, 68; A2 141; A3 L263, L283; VLM layout; review F3 | Shared transport first: img2txt and chat-model calls from parse mode through the egress adapters (figure description, auto_keywords/questions, metadata schema, tag_kb). Then per branch, census order, each with a fork-vs-Go oracle: picture/VISUAL (1394 docs), book (1405), html (183), `.doc` (Tika in the lab image), docx, md/txt/csv/xlsx/json; the parser ids the fork does not specialise (`paper`, qa, table, resume, laws, presentation, one, email, tag, audio, manual) run the upstream Go chunkers (`pipeline/builtin_registry.go:28`) on fork-profile datasets through WP1's writer, one slice plus a smoke per id; **custom ingestion pipelines on fork datasets**: admit `pipeline_id` (`dataset/fork_routes.go:210-212`) and dispatch fork documents to the pipeline executor (`ingestion_service.go:1290-1293`) with a design for pipeline canvas vs fork parse path (enumeration first); parent chunks; heading-prefix re-embed; VLM layout (1 dataset); PP-OCRv6 and the legacy-vision / other-sparse write layout (R10) last | 34.5 (transport 5.5, picture 3.5, book 3.5, html 1.25, doc 2, docx 1.25, text family 2.5, upstream chunkers incl. paper 6.75, custom pipelines 3.5, R7 1.25, R7b 2, VLM 1.25, PP-OCR 3.5, R10 3.5, R10b 0.25 = 41.5, shared admission; J) | WP1 for the upstream-chunker and custom-pipeline slices | sol; astra narrow on the pipeline dispatch (state) |
| **WP7 Chunk edits + vision-point sync** | A1 3; A2 131, 167, 168 (service half); A3 L275; A5 R12 | Vision-region availability on switch; chunk-level region delete in `RemoveChunks` with the dup-id ordering; GROUP/compile point exclusion in Go chunk list/get; add/update on vision documents through WP1's derive (dense, lexical, sparse, vision points) | 5.5 | WP1 | sol; **astra** narrow (state) |
| **WP8 Vendored-test bundle + S pins** | A3 B1 rows (33); A1 16, 25, 27, 31, 33, 34, 56, 70, 76; A2 103; A4 2b-4b, 2c-D4 | Run the about 25 unrun vendored chat/ingest test files in the lab image, triage environmental failures; one live 2-turn replay and one forced-REJECT stub turn; provider-management pins against the fork goldens (idempotent add, status dispatch, 3-part ids); Docling formula page; vision-cache rows closed as N/A if no worker loads local weights | 5 | WP0 deployed | sol |
| **WP9 Eval, coverage, gold, feedback** | A1 42 (API), 43, 49, 67, 73; A2 87, 97, 111, 139, 140; A4 2a-2..2a-10; A5 L495 backend, L501 backend | Coverage POST/GET + job runner + sidecar probe mode; gold-set CRUD and store (fresh JSONL under logs/); evaluation run job over forkquery with the three scoring tiers; abstain gold export + abstain_eval; citation-feedback journal (fsync file + dir, accessible gate) and the session-message route | 12 | WP3 (evaluation uses the adapter) | sol |
| **WP10 Citation UI (f3b) + tabs** | A1 5, 39, 42 (UI), 47, 80; A2 92, 94, 98, 135, 157; A3 L213, L219, L220, L248; A5 L495/L501 frontend; small UI: A1 13, A2 88, 144, A4 2d-4 | Fork citation components in the lab web (popover, chips by modality, members strip, hover zoom, sources table, display_positions, kind allowlist); office-viewer evidence jump; EPUB citation jump; Evaluation and Corpus-gaps tabs; the four S UI fixes | 14 (f3b 5 per plan_v2 30-50 h, viewer 3.5, EPUB 1.25, tabs 4.75, S fixes 1; J) | WP9 for the tabs | sol |
| **WP11 Connectors + service rows** | A5 R15; A2 149; A3 L276; A1 37, 15, 74, 51 (build-now); A4 2d-6, 2b-1d routes; A3 L274; A2 112 | Syncer into fork-profile datasets (admit pool, sidecar mounts); RUNNING-orphan reaper; token-usage accounting from worker counts; default-model seeding by clone; VG build-now/cancel/trace routes + UI; rail refresh; probe hints; vision-retrieval env bootstrap | 9 | none | sol |
| **WP12 Register items (lab)** | RC-101, 103, 104, 107, 112-117 (verify closure), 120/121 implement, 123 pin, reach checks 102/106/109/111/115 | Per the register entries; RC-120 design v2 is in its final review (handover R71) | 6.5 | WP0 | sol |
| **WP13 Deployment stack** | A1 64; A5 10b; R14 infra half | Production compose from the lab compose (data-store names already neutral); Jina HF runtime (`server.py` with unconditional dtype) and `jina-reranker-m0` as owned services with the recorded flags; cloud forwarders/allow-list; `--migrate` procedure; backup/restore scripts; GPU shared with production until it retires | 3.5 | none | sol |
| **WP14 Working-stack acceptance + browser pass** | A5 G3, G5, G6 (reload), G7, G10, G11 | Image-retention cell; A7/A8 restart/disconnect cells; A6 reload equality; A9 two users; Playwright pass of A3 on the lab web (needs the operator); compile/agent/search cells with scripted LLM; then A1-A12 as one recorded run with citations rendered in rf-chat-go (D21 made it the acceptance renderer); a second short browser pass for the WP10 tabs before the tag freeze | 9 | WP2-WP7, WP5; WP10 before the tag freeze (D13) | sol |
| **WP15 Phase 8** | ledger Phase 8 | Rehearsal on a fresh stack at the cutover tag; canary dataset re-upload + re-ingest at measured rates; restore drill; rollback plan; cutover runbook and approval; staged re-ingest of the remaining datasets; post-cutover smoke per dataset and log scan | 7 (+ re-ingest wall clock, unsized: no page census) | WP13, WP14, tag freeze | sol |
| **WP16 SQL retrieval for fork datasets** | `field_map`/text2sql refusal (`chat_fork.go` `RefuseSQLRetrieval`); `RunSQL` reject (`docengine.go:97-98`); review F7 | Smallest design that delivers upstream's SQL retrieval (`engine/elasticsearch/sql.go:89-105`) on Qdrant datasets: mirror table-parser chunk fields into a MySQL side table at index time (fork datasets with a `field_map`), implement `RunSQL` as a bounded SELECT translator over that table, lift the chat refusal, pins with scripted text2sql output. Alternative: an ES side-store (larger). Decision 10 may replace this WP with an explicit scope exception | 5 (L+, J) | WP1 (index-time hook) | sol; astra narrow on the SQL grammar bound |
| **WP17 Upstream merges during the window** | review F12; D15 history (rc2 → rc3: merge plan r2, astra r1 NO-SHIP, redeploy; commits `5b8b2c0d4`, `0aef34f67`, `c71bb283b`) | Each upstream tag merged: merge plan, astra review of the plan, Mergiraf/rerere resolution, invariant verifier, build-rc3 + deploy, re-run of the touched goldens; new upstream capabilities enter scope under rule 1 and are counted in the growth allowance. BP: pin the cutover base to the next upstream GA tag plus at most one later tag; freeze-aware (no merge after the tag freeze) | 4 per merge (J from D15: about 2 calendar days with two astra rounds); scenario count below | none | plan + diff: **astra** (as D15) |

**Base total: about 177 agent-days** (sum of WP0-WP16; J on every overlap reduction) plus WP17 per scenario. With the
15 % allowance for rows that grow on enumeration (the first-shot rule makes each WP enumerate before design; new upstream
capabilities land in it too), applied to every scenario: about 204 before merges.

Ledger phases: 1-5 are superseded by the recorded gates (D, F-h, W1/W2, A1 enrichment, VG); Phase 6 (full parity) closes
with WP14's recorded A1-A12 run; Phase 8 is WP15.

Not counted: operator time (decisions, browser pass, approvals, re-uploading 11,229 documents), wall clock of builds and
re-ingest, and paid LLM runs (none planned).

## 3. Critical path and order

```
WP0 (1 wk wall) ─► WP1 engine layer (astra) ─► WP2 compile pipelines ─┐
                                              ├► WP7 chunk edits      │
                                              └► WP16 SQL, WP6 slices ├─► WP14 acceptance ─┐
WP4 chat lifts (use_kg waits for WP2) ────────────────────────────────┤                    │
WP5 API/rf-chat, WP6 parsers, WP13 stack ─────────────────────────────┘                    ├─► tag freeze ─► WP15 Phase 8
WP3 adapter ─► WP9 eval ─► WP10 citation UI + tabs (second browser pass) ──────────────────┤
WP8 tests, WP11 connectors/service rows, WP12 register, WP17 merges (last one before) ─────┘
```

- Two co-critical chains feed the freeze: WP0 → WP1 → WP2 (4.5 + 14.5 + 20 = 39 agent-days) and WP3 → WP9 → WP10
  (5 + 12 + 14 = 31, plus the operator browser pass). Both start on day 0 in separate worktrees. Even with unlimited
  parallelism the first chain is about 8-9 weeks of calendar (J); the plan is throughput-bound, not chain-bound, so
  parallel worktrees matter: WP3, WP4 (minus use_kg), WP5, WP6 (sidecar branches), WP8, WP11, WP12, WP13 have no
  dependency on WP1 and start now.
- **Tag freeze rule:** the cutover tag is frozen only when every required WP (WP1-WP13, WP16, and the last planned WP17
  merge) is merged and WP14's recorded A1-A12 run has passed. After the freeze only register fixes land; no required
  feature work may follow it.
- Order inside the parallel set follows the census: picture and book parsers, cross-language chat, rf-chat alias, Jina
  provisioning first; PP-OCRv6, AIMLAPI, fork GraphRAG extras last.
- Shared-resource constraint: one lab stack; merges need the ingestor stopped and the sidecar is live-mounted; P5 (35 h)
  and a VG build (16 h) hold the lab. Schedule those at WP0 and keep later live cells short.
- Re-ingest starts as soon as WP6's first branches land (canary dataset), in the background of WP14.

## 4. Estimate

Derived (velocity.md, explorer): 14-15 merged slices/week in W43-W44, 5 in W45; sampled slices ran 0-2 calendar days from
enumeration to merge (D24 A/B, VG follow-up, P2). Judgment: the eight "3b slices" were S, D24/P2/VG follow-up about M-L,
enrichment S1-S6 about XL; that gives about 10 agent-days merged per week (expected), 14 at the W43-W44 cadence with
parallel worktrees (optimistic), 6 under the caps (pessimistic). Caveat: that velocity was measured on seam/parity work;
WP1 and the parser oracles are different work and may run slower.

| Scenario | Effort (177 base × 1.15 = 204, + WP17 merges) | Rate | Weeks | Serial wall clock + holidays | Done (from 2026-11-07) |
|---|---|---|---|---|---|
| Optimistic | 204 + 2 merges × 4 = 212 | 14/wk | 15.1 | +0.5 wk | **2027-02-24** |
| Expected | 204 + 3 merges × 4 = 216 | 10/wk | 21.6 | +2 wk (P5, VG, rehearsal, late Dec) | **2027-04-21** |
| Pessimistic | 204 + 5 merges × 4 = 224 | 6/wk | 37.3 | +2 wk | **2027-08-09** |

The growth allowance is applied to every scenario (review F13); the optimistic case therefore assumes the allowance is
consumed but the W43-W44 cadence holds. Merge counts follow the window length at roughly one upstream tag every two to
three weeks (rc2 2026-10-23, rc3 2026-11-03), capped by the BP pin in WP17.

Assumptions: operator decision latency under 1 day (BP default applies otherwise); Fable at 1/7 weekly budget per day and
implementers on sonnet/opus tiers; review rounds capped at 2 per unit; astra only where named; P5 about 35 h and VG builds
about 16 h run unattended; the browser pass and Phase 8 approvals need the operator; no paid LLM runs; re-ingest wall clock
excluded (see risk 1); WP16 counted (drops 5 days if decision 10 grants the exception).

## 5. Risks and unknowns

| # | Risk / unknown | Effect | Mitigation |
|---|---|---|---|
| 1 | Fresh deployment re-uploads and re-parses 11,229 documents (9,418 PDF, 1,378 images); no page census; vision encodes about 9 s/page on GPU (recalled from earlier notes, not re-measured this session) | Weeks of wall clock after "code done"; operator upload effort | One read-only prod page-count query; canary dataset first; staged re-ingest in the background of WP14; Jina GPU shared with prod until retire |
| 2 | WP1 is new ground (Go rows need the fork's `text_lexical`; `COVERAGE.md:57`) | Every compile pipeline and chunk edit waits on it | Enumerate first, astra once on the design, derive mode reuses the index-mode tokenizer; no feature WP starts its engine half before WP1 is merged |
| 3 | Column split `type_kwd` vs `knowledge_graph_kwd` (writer.go:676 vs component.go:659-697) may let Go-written rows into fork retrieval (inferred, unverified) | Wrong evidence in chat | WP1 verifies one live row per kind against `shapes.go` and pins it |
| 4 | TCM's KG is lost; VG entity alignment read it | VG graph quality on TCM after cutover | §4 acceptance runs without KG; KG rebuild only with a local model as an operator-run step after cutover (decision 2) |
| 5 | Velocity measured on seam work; weekly caps; one shared lab | Expected date slips toward pessimistic | Keep 3+ worktrees busy on WP1-independent packages; stop/start the ingestor only in batched merge windows |
| 6 | Vendored-test bundle may expose fork-behaviour gaps (B1 triage) | New rows | Each gap goes to the register, sized, and into WP12 |
| 7 | https egress breadth (4 cloud hosts + web-search providers) | Chat lifts blocked | Allow-list by named host with the audit hook; forwarders only where TLS termination is needed |
| 8 | Phase 8 rehearsal on a "newer tag" while the branch moves daily | Rehearsal drifts from the cutover build | Freeze a cutover tag after WP14; only register fixes after it |
| 9 | Operator-dependent steps (browser pass, approvals, re-upload) | Idle agent time | Schedule them at WP14/WP15 boundaries, announce one day ahead |
| 10 | `use_kg`/`tag_kb_ids` in the vendored Python not confirmed (grep truncated) | WP4 sizes move by about ±1 day | Confirm in WP4's enumeration |
| 11 | Upstream merges over a 3-7 month window: each tag costs about 4 agent-days with astra (D15 precedent) and rule 1 makes new upstream capabilities scope | Calendar and scope drift | WP17: pin the cutover base to the next GA tag plus at most one later tag; no merge after the freeze; new capabilities sized into the allowance at each merge |
| 12 | WP1 touches every DocEngine caller (compile, memory, skills, wikisearch, datasetnav, chunk edits, connectors); a missed caller surfaces late | Late failures in WP14 | WP1's CodeGraph `impact` enumeration is reviewed before design; each caller gets a pin or a named refusal |

## 6. Operator decisions (priority order, BP recommendation applied unless overruled)

| # | Decision | BP recommendation |
|---|---|---|
| 1 | WP1 design: sidecar derive through the gateway vs a Go port of the fork tokenizer for `text_lexical` | Sidecar derive: Go stays the applier, tokenizer parity by construction; port later only if latency bites |
| 2 | TCM knowledge graph at cutover: none, or rebuild with a local model (VLLM Qwen3) as an operator-run step | Rebuild with the local model after cutover acceptance; never a paid public LLM; VG §4 is accepted without it |
| 3 | Cutover UI: rf-chat-go first or f3b lab-web citation UI first | rf-chat-go first (WP5, 6 days, covers production's renderer); f3b in WP10 before Phase 8 but not blocking rehearsal |
| 4 | Eval/coverage/gold/feedback (WP9) before or after cutover | Before, scheduled after WP3; rf-chat degrades gracefully meanwhile, so it can slip past rehearsal without blocking it |
| 5 | https at query time: named-host TLS allow-list in the worker vs one forwarder per host | Allow-list with the existing audit hook; forwarders only for hosts that need TLS termination |
| 6 | Detached generation (inv 24) and partial persist on silence cut (76y): implementation order inside WP4 | Required unconditionally (fork feature); implement early in WP4 so the WP14 A7/A8 cells exercise the detached path; no dependency on upstream behaviour |
| 7 | Jina runtime and reranker: own services in the new compose vs keep production's containers until prod retires | Own services with the recorded flags/dtype, GPU shared until prod retires; smoke in WP13 |
| 8 | Parser-branch order and the upstream-chunker route for non-fork parser ids | Census order (picture, book, html, doc, docx, text family); upstream Go chunkers on fork datasets for the ten unspecialised ids |
| 9 | Re-ingest plan: page census query, staged re-upload, who uploads | One read-only page-count query now; operator re-uploads per dataset in census order; canary first |
| 10 | SQL retrieval on Qdrant datasets: build WP16 (MySQL side table + bounded `RunSQL`, 5 days) or grant an explicit scope exception (the fork on Qdrant refuses it too, `qdrant_conn.py:2000-2001`) | BP: build WP16, ordered after WP1 and before the freeze; the exception is the operator's alternative, recorded in the ledger if chosen |
| 11 | R10 (legacy vision-retrieval models, other sparse modes/models): order inside WP6 | In scope unconditionally (refused at runtime for any dataset choosing it); ordered last in WP6 because no production dataset needs it on a fresh deployment |
| 12 | RC-57 (enrichment silent no-op outside element-grouping mode) | Fail closed with a named reason, pinned, in WP0 |
| 13 | Cutover tag freeze point | After every required WP (WP1-WP13, WP16, last WP17 merge) is merged and WP14's recorded A1-A12 run has passed; register fixes only afterwards |
| 14 | Upstream base for the cutover (WP17): next GA tag only, or track every tag | Pin to the next GA tag plus at most one later tag; each merge with plan + astra as D15 |

## 7. Unverified (carried into the WP enumerations)

Column split effect on fork retrieval (risk 3); how VG rows reach Qdrant (gateway vs Go client); whether `ModelFactory`
reads the egress-rewritten `base_url` for compile calls; `RetrievalChunk` shape from `WorkerResult.Ranks`; lab closure of
RC-112/113/116/117; `use_kg`/`tag_kb_ids` in the vendored `dialog_service`; production page counts; whether any lab worker
loads local vision weights (A1 56/70/76); whether production dialogs set `vision_rerank_id` (A3 L244).

## §4b Calibration against measured delivery (operator challenge, 2026-11-07); supersedes the §4 calendar dates

The operator rejected the §4 dates: upstream merges took hours, and the dates contradicted earlier predictions by
months. Git confirms it (`git log --first-parent --merges spike/go-qdrant-rc1`; first side-branch commit → merge):
- **Upstream merge D15 (rc3):** 09:50 → 19:48 on 2026-11-03, about 10 h including the merge plan and the astra
  review. D14 (rc2) carried no lab-authored commits. WP17's 4 agent-days per merge is about 10x too high: use 0.5 day.
- **Implementation wall clock per merged slice since 2026-10-20:**
  - most slices: 0.1-3 h (3b slices, D24 a/b, EPUB, F-SET-4, RC-24/25/26, W2b/W2c);
  - VG follow-up: 5 h (U1-U15, 37 commits);
  - r34 re-vendor: 7 h;
  - W2d chat seam: 18 h;
  - P2: 45 h;
  - enrichment S1-S6: 49 h.
- **Whole VG follow-up slice, enumeration through design rounds, reviews, implementation and merge:** about 1.5
  calendar days (2026-11-05 → 2026-11-06 13:26). Sized by this plan's table it would be XL (7).
- **This session (2026-11-06/07):** about 12 plan-days of work in about 1.2 calendar days, with parallel worktrees:
  RC-119, RC-120, lock-order + R2-4, the Go source-name fix, the fence pins, two designs, and the readiness audit.

**Corrected conversion.** Size classes stay valid as relative weight. Calendar time per class, measured end to end
with reviews: S ≤ 2 h, M 2-8 h, L 0.5-1.5 days, XL 1.5-3 days, upstream merge about 0.5 day. Sustained throughput
is bounded by the usage budget, not by agent speed. Measured: about 50 plan-days/week while the budget is unlimited;
the operator caps (Fable 1/7 per day, weekly limits) roughly halve that or worse.

**Corrected estimate.** 177 plan-days (204 with growth), with merges at 0.5 day each:

| Scenario | Plan-days per week | Engineering done | Completion (with Phase 8 and the re-ingest) |
|---|---|---|---|
| Optimistic | 40 | about 5 weeks | about 2026-12-12 |
| Expected | 25 | about 8 weeks | about 2027-01-09, with the year-end slow-down |
| Pessimistic | 15 | about 14 weeks | about 2027-02-20 |

Add the serial wall clock on top: P5 about 35 h, a VG build about 16 h, and the operator browser pass.

**Re-ingest, measured** (one read-only production SELECT, 2026-11-07, parse tasks by document suffix):
- Of 9,451 PDFs (306 GB), only 116 have ever been parsed: 32,463 pages. The rest are uploaded or synced and never
  parsed. All documents together hold 142,344 chunks.
- What production actually has indexed is therefore about 32k PDF pages, the EPUBs and the images.
- At about 10-13 s/page Docling CPU (2 workers), with about 9 s/page vision on GPU overlapping, re-ingest is about
  3-5 days of background wall clock. It runs in parallel with WP14, so it does not set the end date.
- Unparsed files need storage or connector re-sync only.

The §4 figures (2027-02-24 / 04-21 / 08-09) are withdrawn.

## Review cap reached (r2, sol, 2026-11-07): OK WITH RECORDED GAPS (`review_readiness_plan_r2.md`)
Binding on the next step (BP decision under the overnight mandate; no v3 round):
- **R2-1 (WP16):** SQL retrieval needs a bridge into the Python fork chat path. `dialog_service.async_chat`'s
  `use_sql` returns None on Qdrant. The bridge also covers the MySQL-dialect text2sql and repair prompts, MySQL
  `addKBFilter`/`buildChunkFetchSQL`, and who keeps the side table current on delete and reparse. Re-size WP16 to
  about 8-10 plan-days when it is designed.
- **R2-2 (WP14/D13):** the freeze needs WP14's A1-A12 run passed AFTER the last merge (connector, register or
  upstream). WP14 re-runs after any late merge.
- **R2-5 (WP6):** the custom-pipeline lift covers both refusal sites (`fork_routes.go:210` and
  `forkrun/admit.go:146,256`, `runner.go:239`), and amends rebase invariant L19 plus its verifier in the same commit.
- **R2-3/R2-4:** superseded by §4b (merges at 0.5 day; the chain lengths through WP14/WP15 are 48/55 plan-days, which
  at the §4b rates is about 1.5-3 calendar weeks).
