# Gate F — fork settings through the Go API (plan v1, 2026-10-08)

Research: `fork_settings_map.md` (fork write path §1, lab today §3, production §4, options §5, gaps §6).
Rules: L1 as amended 2026-10-08 (the lab may change the fork's part to fit upstream; no working production function
retired; vendored changes recorded), L2–L28, AGENTS.md. Done already: lab admission's `llm_extras` follows the fork's
gate (214e36c71, 7beb8ed95), which removes gap G2's main blocker (the UI's default empty `metadata` schema).

## Outcome
On a fork-profile dataset, a lab user (or the fork frontend, gate after this) can create, update and read the
dataset's fork settings and update a document's, through the same REST contract as the fork — same request forms
(flat keys and the `parser_config.ext` envelope), same validation and messages, same defaults, same merge rules,
same vision guards and in-place effects, same reparse triggers — stored in the fork tables (L18) and read by the
runner unchanged. Today none of this is possible (acceptance runs write the fork tables with SQL).

## Scope
In: `POST /datasets`, `PUT /datasets/<id>`, `GET /datasets[/<id>]`, `PATCH /datasets/<id>/documents/<doc>`, document
upload's config snapshot, `POST /documents/ingest`'s `enable_vision_rag`/`apply_kb`, the vision write-time rules,
the `ocr_override`/template-group reparse triggers — for datasets with a fork profile. Non-fork datasets keep the
upstream path unchanged. Out (later gates): the frontend (fork settings UI), `PUT …/metadata/config` routes
(metadata extraction is refused at run time as `llm_extras` when enabled), embedding re-check route (Go has its own).

## Design

### F1 Validation: the fork's own models in a validator worker
The fork validates at the HTTP edge with strict pydantic models (`api/utils/validation_utils.py`: `CreateDatasetReq`,
`UpdateDatasetReq`, `UpdateDocumentReq`, `ParserConfig` with ~90 fields, `OcrConfig`, `RaptorConfig`,
`GraphragConfig`, model validators, message formatter). Their import chain is light (pydantic, quart/werkzeug for
types, constants; no DB, map §5.2). Go calls them in a long-lived `validate` worker built on Q1's worker framework
(same framing, deadline and recycle rules; a separate process, small, started with the API; measured import cost
and RSS recorded before slice F-b). Request `{kind: dataset_create|dataset_update|document_update, payload}`;
response `{ok, dump (by_alias, exclude_unset as the fork's route), error: {code 101, message exactly as
format_validation_error_message}}`. Message and strict-type parity by construction; the vendor bump brings model
changes. If the worker is down, settings writes fail named (fail closed).

### F2 Normalizers and merge rules: ported to Go, pinned by a golden corpus
The pure helpers that live in DB-importing fork modules are ported to Go: `get_parser_config` (base + per-method
defaults incl. env-driven `vision_sparse_mode/model`), `deep_merge`, `_flatten_parser_config_ext` (top-level and
`raptor.ext`), `_merge_parser_config` (deep merge, never delete), `merge_document_parser_config` (raw merge, `ext`
kept and flattened, reset keys), `DocumentService.update_parser_config` merge, `parent_child` flattening (F-SET-5
behaviour mirrored), `document_ocr_override_changed`, `ensure_tenant_model_id_for_params` (Go model tables),
`remap_dictionary_keys`. A sidecar test runs the vendored functions (importable under the inert-config ORM guards, or
by extracting their source; decided in F-a) over a corpus — every production KB config shape (map §4, keys only, no
production values copied beyond shapes), the fork UI's save bodies, edge cases (empty, `ext`-only, nested raptor
aliases, `parent_child` on/off) — and writes `testdata/fork_settings_golden.json`; Go asserts equality.

### F3 Storage and document model (C5)
- Dataset: `fork_dataset_profile.parser_config` holds the fork's stored KB config (create: defaults + provided;
  update: merged). `knowledgebase.parser_config` of a fork dataset stays upstream's DSL default and is unread
  (documented).
- Document: at upload, a full snapshot of the dataset config into `fork_document_config` in the document's insert
  transaction (the fork's deep copy, plus the allow-listed `table_column_*` form fields); PATCH merges into that row as
  the fork does; the runner's replace semantics (runner.go:229-233) then equal the fork's (task `parser_config` = the
  document row, `kb_parser_config` = the live dataset config). Existing lab documents without a row keep today's
  behaviour (profile config).
- L18 amended: the profile marker stays immutable (it routes the run); the fork config is writable through these
  routes; the entity comments are corrected.

### F4 Routes (Go handlers, fork-profile branch)
- Create: request fields as the fork (`avatar`, `description`, top-level `ext` accepted; aliases `embedding_model`,
  `chunk_method`), F1 validate (dump with defaults), service steps in the fork's order (pop `ext`,
  `auto_metadata_config` mapping, ext flatten, tenant model id resolution, `get_parser_config` + `llm_id` default from
  the tenant, `_verify_vision_retrieval_selection` with the fork's rewrite rules and messages using Go's model
  resolver), one transaction with the KB row and the profile row.
- Update: F1 validate (partial, `exclude_unset`, F-SET-3 mirrored), service order as `update_dataset`
  (`dataset_api_service.py:564-813`): empty-request message, ownership, ext/metadata pops, tenant ids, parent_child
  flatten, merge, vision guards (F5), chunk-method change rule (new method defaults + the 18 vision keys), vision
  model re-verify, name uniqueness, embedding availability, pagerank, write, unparsed-document propagation (F5).
- GET: for fork datasets the response carries the stored fork config as `parser_config` plus
  `fork_profile: "fork-python-v1"` (the frontend gate's per-dataset signal), `chunk_method`/`embedding_model`
  remapping, `graphrag_effective_limits`.
- Document PATCH: F1 validate (`UpdateDocumentReq`), raw merge into `fork_document_config`, reset keys, triggers:
  `chunk_method` (reset with the new method; with no `parser_config` the fork overwrites the stored config with
  method defaults — F-SET-1, see operator question), `pipeline_id`, `ocr_override` change, template-group change →
  run lease, `forkGuard.Purge()`, reset to UNSTART (existing Go reset path; the fork's refusal message when the
  prior parse is active). Go's current refusal of any edit while running stays only where the fork also refuses.
- Ingest: `enable_vision_rag` request key (bool-checked) and `apply_kb` (copy `llm_id`, `enable_metadata`,
  `metadata` from the dataset config into the document row).

### F5 Vision write-time rules (C8, Gate V)
Under the tenant lock that guards vision collection writes: refuse `enable_vision_rag` flip and
`vision_retrieval_id` change when the dataset has chunks (fork messages); sparse mode/model change →
`DeleteSparseVectorsByDataset` (per-dataset and legacy collections) and rewrite `fork_dataset_profile.vision_settings`;
quantization change → `SetVisionQuantization` (per-dataset collection) and rewrite `vision_settings`; token-pool
change logged only; then propagate changed vision keys to the dataset's documents with no chunks and progress ≤ 0
(the fork's change-only rule, its warning when it overwrites a document opt-out). Also fixes D-1's message loss for
these cases because the change is refused or applied at write time.

## Invariants
L18 amended (writable fork config, immutable marker, snapshot document rows). L30 (new): fork settings on
fork-profile datasets go through the fork's validators (validator worker) and Go ports of the fork's merge rules,
pinned by one golden corpus; vision changes are refused or applied at write time with `vision_settings` rewritten
under the tenant lock.

## Acceptance
1. Golden corpus both sides; F1 worker tests (messages, strict types, partial update); every pin mutation-checked.
2. Route tests per fork behaviour in map §1 (create defaults, `ext` both forms, update merge-no-delete, chunk-method
   change, GET shape, PATCH merge and triggers, ingest keys), each against the golden or the fork's messages.
3. Vision: refusals with chunks, sparse wipe and quantization applied and `vision_settings` rewritten, a vision range
   after each change succeeds, propagation to unparsed documents only.
4. Live: create a fork dataset through the API with Docling + vision + TOC + `ocr`, upload, parse — no SQL — and the
   run uses exactly the stored config (plan request captured); a document `ocr_override` change resets and reparses.
5. Review: gpt-6.1-sol on this plan, then each slice diff.

## Slices
F-a corpus + golden generator (vendored functions) + import-cost measurement; F-b validator worker; F-c Go ports +
golden test; F-d routes and storage; F-e vision write-time rules; F-f live acceptance; ledger, L18/L30.

## Operator questions (bundled)
- F-SET-1 (document PATCH with `chunk_method` and no `parser_config` overwrites the stored config with method defaults,
  turning vision off and Docling back to DeepDOC): mirror it in the lab, or fix it in the lab (keep the stored keys as
  the dataset path does) and report it to production? Default if unanswered: fix in the lab, record the deviation.
- Depends on Q1's worker framework (order: Q1-b before F-b).
