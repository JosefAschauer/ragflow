# Gate F — plan v2.1: amendments to v2 after review round 2 (2026-10-08)

Applies to `gate_f_plan_v2.md`; review `review_gate_f_plan_v2.md` (DO NOT SHIP; F1, F2, F3, F5, F14, F15, F18
partial; G-N1–G-N7). Invariant renumbered **L31** (L29 = the dataset-access fix `eb8371ff0`, L30 = Gate Q1).

## `ext` (G-N1, G-N4, F1; replaces v2 F4 "Top-level `ext`")
- `parser_config.ext` (what the fork UI sends): mirrored exactly — flattened into `parser_config` without
  re-validation, as the fork does. No post-merge re-validation of the whole config: production's two largest datasets
  store `overlapped_percent: 0.05` through this path and a strict re-validation would reject a working configuration
  (F-SET-2 stays a recorded fork defect, not changed in the lab).
- Top-level `ext` (not sent by the fork UI; SDK only): each key is moved into the request body **before** validation
  and validated by the fork's own request model (`CreateDatasetReq`/`UpdateDatasetReq`), so `pagerank`, `permission`,
  `language`, … keep their field validators; a key the model does not define is refused by name (closed by the model's
  field set, not by a hand list). This is the only lab change to the fork's write path for F-SET-8; recorded.

## Parser ids (G-N2)
Go stores upstream's ids (`general` for the fork's `naive`, `entity.BuiltinParserAliases`). Rule: everything that
faces the fork — validator worker input, every Go port (`get_parser_config`, chunk-method change detection,
`VISION_PARSER_CONFIG_KEYS` rule), golden corpus, request/response `chunk_method` on fork datasets — uses the fork's
id via `entity.LegacyParserID` on the way in and `BuiltinParserAliases` on the way out. Change detection compares in the
fork's vocabulary, so the fork UI's echoed `chunk_method: naive` against a stored `general` is no change (pinned).
Golden corpus rows cover the alias.

## `llm_id` at create and backfill (G-N3)
From the owner tenant's `llm_id` (`knowledgebase_service.py:499-502`); `Knowledgebase` has no such column.

## Fence for vision-setting changes (F3, G-N5, G-N6; replaces v2 F5 step 1's lock and RUNNING check)
- Lock: the tenant-wide `forkindex_ragflow_<tenant_id>` lock that every index call holds (`fork_document.go:98-101`),
  try-acquired for a few seconds; on failure the change is refused by name ("an index call of this tenant is running;
  retry"). Refusal scope is tenant-wide; recorded.
- Generation: `fork_dataset_profile` gains `settings_generation` (int). A vision-setting change increments it inside the
  config transaction while holding the lock. A run records the generation when it starts; every index call, under the
  same lock, compares the dataset's current generation with the run's and fails the run by name ("dataset vision
  settings changed during the run; re-run") before any vision write. This fences runs that start between the check and
  the change (G-N6) without scanning documents; the v2 RUNNING/SCHEDULED check is dropped.
- Shared-schema note (AGENTS.md): the new column is Go-only (the table is Go-owned, L18); migration in
  `internal/dao/migration.go`.

## Interim settings page (F15)
Until the frontend gate serves the fork UI for fork datasets, a `PUT /datasets/<id>` on a fork dataset whose
`parser_config` is component-scoped (keys with `:`, what the lab's Go settings page sends) is refused by name
("fork dataset settings use the fork's parser_config"), instead of being stored in the unread
`knowledgebase.parser_config`. Recorded as a temporary UI limitation.

## Partial items (F1, F2, F5, F14, F18)
- F2: the backfill writes full snapshots in one migration transaction per dataset; the migration is idempotent (rows
  that exist are left alone) and pinned by a test that runs it twice.
- F5: store steps are idempotent and ordered after all refusals; a failing store step leaves config and
  `vision_settings` unchanged and returns a named error (retry repeats the idempotent step).
- F14: list, PATCH and upload responses project `fork_document_config` for fork datasets (pinned per route).
- F18: `apply_kb` copies `llm_id`, `enable_metadata`, `metadata` from the dataset config into the document row (the
  fork's three keys) inside the ingest request's transaction.

## Fork defects (G-N7)
F-SET-9 (side effects before later refusals in `update_dataset`) and F-SET-10 (document PATCH writes the config before
the reset can refuse) entered in `../fork_defects_for_production.md` with this revision.
