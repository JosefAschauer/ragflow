# Gate F — plan v2.2: amendments after review round 3 (2026-10-08)

Applies on top of `gate_f_plan_v2.md` + `gate_f_plan_v2_1.md`; review `review_gate_f_plan_v2_1.md` (DO NOT SHIP; blockers
N1 and F5; partial F1, F2, F14, F18, G-N2, G-N3, G-N4; new N2–N6). Operator (2026-10-08): write v2.2 and review once
more; F-SET-1 is fixed in the lab.

## Top-level `ext` (N1, N3, N4, G-N4; replaces v2.1 "Top-level `ext`")
- Inside the validator worker, after it decodes the raw request bytes (so strict typing is not lost, N4): the
  top-level `ext` keys are checked against the request model's field set **minus `ext` and `dataset_id`**; any other
  key (incl. a nested `ext`, server-owned columns such as `tenant_id`, `created_by`, counters) is refused by name.
- The admitted keys are validated by building the request model a second time with them as fields (their own
  validators run); the moved values are then applied **in the fork's order** — after validation and after the
  `auto_metadata_config` mapping, so an `ext` key wins over the same body key exactly as in the fork
  (`dataset_api_service.py:326-348, 585-607`); the fork's merge of the raw `ext` dict after validation is not done
  (that merge is F-SET-8). Pinned: nested `ext`, `dataset_id`, a server column, body/`ext` collision.
- `parser_config.ext` (the fork UI path): mirrored without re-validation (v2.1, unchanged).

## Store steps on absent collections (F5 blocker)
`DeleteSparseVectorsByDataset` and `SetVisionQuantization` on a collection that does not exist (the legacy tenant-wide
collection in the lab always; the per-dataset one before the first vision ingest) count as **done**, as the fork's
`try/except` does (`dataset_api_service.py:666-680, 705-716`); only a failure on an existing collection refuses the
change. The window between a store step and the config transaction (the fork has it too) is recorded; the store steps
are idempotent, so a retry completes it. Pinned: change with no collection; with the per-dataset collection only.

## Backfill (F2)
For **every** fork profile (not only `{}`): stored config = `get_parser_config(fork parser id, stored)` (idempotent:
defaults under the stored values), `llm_id` filled only when neither `llm_id` nor `tenant_llm_id` is set, from the owner
tenant's current default (the fork's condition, `knowledgebase_service.py:499-502`; the backfill reads today's default,
recorded) (G-N3). Every document of a fork dataset without a row gets a full snapshot. Idempotent; run-twice test; lab
fact: 14 of 24 lab profiles are partial today.

## Fence (N2, N6)
Keep both: (1) refuse a vision-setting change while a document of the dataset is RUNNING or SCHEDULED, checked under the
tenant lock; (2) `settings_generation`, bumped by any change of a `VISION_PARSER_CONFIG_KEYS` key (19 keys incl.
`enable_vision_rag`), read in the same `Profile` call that supplies `kb_parser_config` (`runner.go:192`), compared right
after the index call takes the tenant lock (`sidecar.go:163`), before the gateway — so text-only calls are fenced too.
Pinned: the tail window (a run past its last index call, chunk count not yet recorded) is refused by (1).

## Parser ids (G-N2, N5)
Boundaries named: fork-facing inputs and responses use `LegacyParserID`; fork ids going into Go storage use
`BuiltinParserAliases`. Fork parser ids Go has no template for (`tag`, `resume`) on a fork dataset: stored as the fork
id (fork datasets never run the canvas pipeline, L19) and refused by name at run time as today (`parser:*` deferral).
`audio`: the fork's validator accepts it but `get_parser_config` raises `KeyError` (F-SET-11, recorded); the lab refuses
`audio` on fork datasets at write time with a named error.

## Responses (F14, F15, F18)
- Document list projects `parser_config.metadata` through the fork's `turn2jsonschema` (`document_api.py:934-935`),
  ported and pinned in the golden corpus.
- `PUT /datasets/<id>/metadata/config` on a fork dataset is refused by name until the metadata gate (today it writes
  the unread `knowledgebase.parser_config` and reports success).
- `fork_settings_map.md` §3.2 corrected: Go accepts `apply_kb` and ignores it; Gate F implements it (v2.1).

## F-SET-1 (operator decision: fix in the lab)
A document PATCH with `chunk_method` and no `parser_config`: the stored document config keeps its keys; only keys the
new method's defaults add and the stored config lacks are added (the dataset path's rule, which keeps the vision keys,
applied to every key). Recorded deviation; reported to production (fork defect entry).

## Fork defects
F-SET-11 (`audio` accepted by the validator, `KeyError` in `get_parser_config`) and F-SET-1 entered in
`../fork_defects_for_production.md` with this revision.
