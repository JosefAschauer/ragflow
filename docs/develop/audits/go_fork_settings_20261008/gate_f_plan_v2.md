# Gate F — fork settings through the Go API (plan v2, 2026-10-08)

Supersedes v1 after review round 1 (`review_gate_f_plan_v1.md`: DO NOT SHIP, F1–F25; F1 re-verified by the main
session and recorded as production fork defect F-SET-8). Research: `fork_settings_map.md`. Rules: L1 as amended
2026-10-08 (the lab may change the fork's part; no working production function retired; vendored changes recorded),
L2–L28, AGENTS.md. Done: `llm_extras` follows the fork's gate (214e36c71, 7beb8ed95).

## Outcome
Fork-profile datasets get the fork's settings contract through the Go API — create, update, read, document PATCH,
upload snapshot, ingest keys, vision write-time rules, reparse triggers — with the fork's validation and messages,
stored in the fork tables and run unchanged. Where the fork's write path is unsafe or self-inconsistent, the lab
deviates in the safe direction and records it (F-SET-8, -9, -10, -1).

## Principles for this gate
- Validation by the fork's own models; transport, routing, codes and order by Go (F7, F9).
- **All refusals before any side effect; all side effects before one config transaction** (F5, F19).
- One rule for the recorded vision settings: the record always equals what the collection holds (F4).
- No partial `fork_document_config` row can ever exist (F2).

## Design

### F1 Validator worker (fork models)
Long-lived `validate` worker on Q1's framework, started with the API; `api.utils.validation_utils` imports standalone
(verified clean in round 1). Request: `{kind, route, raw_body_bytes, path_ids}` — the **raw bytes**, decoded in Python
so strict typing sees `8.0` as a float (F9); the path `dataset_id` injected and stripped as the fork's route does (F8).
Response per kind (F9): create → full dump (`by_alias`, `exclude_unset=False`); update → partial dump
(`exclude_unset=True`, partial model validator mirrored, F-SET-3); document PATCH → the validated model's attributes
the route reads plus `ok` (the fork stores the raw body). Errors return the formatted message only; the Go handler
assigns the code and HTTP status per route as the fork does (F7: create/update validation 101; document PATCH 102
after the ownership check). Version pin test: pydantic 2.12.5, pydantic_core 2.41.5, quart 0.20.0 equal production's
(F25). Every lab dataset create on the qdrant engine depends on this worker; while it is down creates and settings
writes fail with a named error (F24).

### F2 Go ports and the golden corpus (F10, F11, F12, F22)
Ported to Go (pure logic): `get_parser_config` (base + per-method; sparse mode/model defaults from a lab setting
pinned to production's `sentence_transformers` / `naver/splade-v3-distilbert`, F12), `deep_merge`,
`_flatten_parser_config_ext` (incl. `raptor.ext`), `_merge_parser_config`, `merge_document_parser_config`,
`update_parser_config` merge, `parent_child` flattening (F-SET-5 mirrored), legacy RAPTOR normaliser (before
validation), template-group normaliser and comparator, `document_ocr_override_changed`, the PATCH reparse decision,
`validate_document_update_fields`, enrichment-override backfill decision, `VISION_PARSER_CONFIG_KEYS` (19 keys,
F10), `remap_dictionary_keys`, `graphrag_effective_limits`. Golden generator (sidecar test tier): the vendored
functions' **source extracted by `ast` from the hash-pinned files** and executed in a namespace with stubbed imports
(F11) over a corpus of production config shapes (keys and types only), fork UI save bodies and edge cases; writes
`testdata/fork_settings_golden.json`; Go unit test asserts equality; a drift test fails when a vendored source hash
changes without regenerating.

### F3 Storage, backfill, document rows (F2, F16, F17)
- Dataset config in `fork_dataset_profile.parser_config`. Concurrent writes: the merge runs in one transaction
  holding the profile row `FOR UPDATE` (F17).
- Document config: a full snapshot of the dataset config written inside `InsertDocument` (every insert path:
  upload, empty, web, file-manager link, syncer — F16), with the fork's allow-listed form fields.
- One-time backfill migration (Go `migration.go`, idempotent): every fork profile with `{}` gets
  `get_parser_config(kb.parser_id)` with the KB's `llm_id`; every document of a fork dataset without a row gets a full
  snapshot of its dataset's config. After it, every writer only merges into existing full rows; no code path may
  create a partial row (pinned) (F2). Lab test datasets are the only data affected.
- Responses that return a document's config (list, PATCH, upload) project the fork row for fork datasets (F14).
- GET dataset: the fork config in a separate key `fork_parser_config` plus `fork_profile`, `parser_config` unchanged,
  so the lab's current Go settings page keeps saving upstream keys until the frontend gate switches fork datasets to
  the fork UI (F15).
- L18 amended: writable fork config, immutable profile marker, full snapshot rows, the `FOR UPDATE` rule.

### F4 Routes (fork branch; closed `ext`, F1/F-SET-8)
- Top-level `ext`: only keys of a closed allow-list (the fork-UI and SDK keys that map to `parser_config` or to
  user-settable dataset columns: `avatar`, `description`, `language`, `permission`, `pagerank` — final list from the
  golden corpus); any other key → named refusal. After the merge the resulting config is re-validated by the worker.
  Recorded deviation (F-SET-8).
- Create / update / GET / document PATCH / ingest: as v1 F4, with the corrections: `UpdateDatasetReq` path id (F8),
  per-route codes (F7), document responses projected (F14), `apply_kb` implemented (Go accepts and ignores it today,
  F18; the map is corrected), `pipeline_id` on a fork dataset refused at write time with the run-time message (F20),
  `chunk_method` without `parser_config` (F-SET-1: the fork merges method defaults over the stored config — F21's
  wording; operator question below).
- PATCH write order (F19): reparse precondition checked **before** writing the config; if the prior parse is active
  the PATCH is refused and nothing is written (the fork writes first, so a retry never reparses: F-SET-10, recorded).

### F5 Vision write-time rules (F3, F4, F5)
Order inside one update:
1. All refusals: fork's enable-flip and model-change refusals (chunks > 0); duplicate name; model re-verify;
   embedding availability; and (lab, recorded) any vision-setting change while a document of the dataset is RUNNING
   or SCHEDULED, or while the collection lease cannot be taken within a short try-acquire (seconds, named refusal) —
   the lease is `forkindex_<collection>` with the L26 lock order (F3).
2. Store steps under the held lease: sparse wipe (per-dataset and legacy collections), quantization change; a model or
   schema change on a dataset with no chunks but an existing (empty) collection drops that collection (F4). A
   failing store step aborts before any config is written (the dropped/wiped state is idempotent on retry).
3. One transaction: profile `parser_config` merge and `vision_settings` reconciled for **all four** recorded keys from
   the merged config (F4), then propagation to the dataset's documents with no chunks and progress ≤ 0 (fork's
   change-only rule; Go's `document.progress` convention pinned against the fork's, round-1 note).
Fork order (side effects before later refusals) recorded as candidate F-SET-9 (F5).

### F6 Reset in Go terms (F6)
The fork branch's reset for `ocr_override` / template-group / `chunk_method` triggers: run lease; `forkGuard.Purge()`
(text, vision, objects, metadata, ledger); document `run` = UNSTART, `progress` 0, `progress_msg` cleared, counters
released unconditionally (not only when `TokenNum > 0`), the ingestion task row reset so status derives UNSTART; each
part pinned.

### Model refs (F13)
Vision model selection: refs the lab resolver cannot run (model UUID, legacy bare name) are refused at write time with a
named message, instead of the fork's rewrite (recorded deviation; the lab admits only canonical refs, Gate V).

## Invariants
L18 amended (above). L30 (new): fork settings on fork datasets = fork validators (worker) + Go ports pinned by one golden
corpus; closed `ext`; refusals before side effects; `vision_settings` always reconciled; no partial document rows.

## Acceptance (tiers, F23)
1. Unit: golden corpus equality, drift test, ports, route logic with fakes, `vision_settings` reconciliation, reset
   parts, closed `ext`, refusal-before-side-effect ordering; every pin mutation-checked.
2. Integration (`integration` tag): validator worker (messages, strict types, partial update, path id, versions);
   vision write-time rules on the lab Qdrant (wipe, quantization, empty-collection drop, try-acquire refusal).
3. E2E/manual (`manual` tag, local only): create a fork dataset through the API (Docling + vision + TOC with the chat
   stub + `ocr`), upload, parse with no SQL — the run's plan request equals the stored config; an `ocr_override`
   change refuses during a run and resets after; a vision quantization change between documents keeps the next vision
   range working.
4. Review: gpt-6.1-sol on this plan, then each slice diff.

## Slices
F-a corpus + `ast` golden generator + drift test; F-b validator worker (after Q1-b); F-c Go ports; F-d storage,
backfill, `InsertDocument` snapshot, projections; F-e routes (closed `ext`, codes, PATCH order, ingest); F-f vision
write-time rules; F-g reset; F-h acceptance; ledger, L18/L30.

## Operator question
F-SET-1: on a document PATCH with `chunk_method` and no `parser_config`, the fork merges the method's defaults over the
stored config (vision turns off, Docling returns to DeepDOC). Mirror, or fix in the lab (keep the stored keys, as the
dataset path keeps the vision keys) and report to production? Default if unanswered: fix in the lab, recorded.
