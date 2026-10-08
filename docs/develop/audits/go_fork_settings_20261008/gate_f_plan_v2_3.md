# Gate F — plan v2.3: text fixes after the v2.2 review (2026-10-08)

Applies on top of v2 + v2.1 + v2.2; review `review_gate_f_plan_v2_2.md` (SHIP WITH FIXES; no blocker). Implementation
may start on v2 … v2.3 (the validator worker reuses Q1-b's worker framework: F-b after Q1-b is committed with its fixes).

- **F5 / V22-6:** "absent collection = done" is decided by an explicit `CollectionExists` check before each store step
  (never by mapping `ErrScope`/404, which `DeleteSparseVectorsByDataset` also returns for a bad scope). On an existing
  collection the fork logs a store-step failure and still saves the config; the lab refuses instead — recorded
  deviation (a saved config the collection does not reflect would fail the next vision write).
- **F18 / V22-1:** `fork_settings_map.md` §3.2 corrected in this commit (Go carries `apply_kb` and ignores it).
- **V22-2:** the document-level `PUT …/documents/<doc>/metadata/config` on a fork dataset is refused by name too (it
  writes `document.parser_config`, which a fork run never reads), until the metadata gate.
- **V22-3:** the `turn2jsonschema` call is `document_api.py:936-937`.
- **V22-4 (`audio`, G-N2):** F-SET-11 narrowed (create, and a switch without `parser_config`). The lab stores `audio`
  like `tag`/`resume` (a switch with a `parser_config` is saved, as in the fork) and refuses it by name at run time
  (`parser:*` deferral); a create or a switch without `parser_config` answers the lab's named error instead of the
  fork's `KeyError` — recorded deviation until the fork fixes F-SET-11.
- **V22-5 (second validation of `ext` keys):** the second build is the request **body with the admitted `ext` keys
  overlaid**, plus the injected path `dataset_id` on update; only the `ext` keys are taken from its dump (by alias).
  Pin: a create with `{name, ext: {description}}` succeeds; an update with `ext: {language}` validates `language`.
- **V22-7 (aliases):** `ext` keys are admitted by field **name**; the aliases `chunk_method`/`embedding_model` in `ext`
  are refused (in the fork they never collide with the body, while `parser_id`/`embd_id` do) — recorded under the
  F-SET-8 deviation. `ext.auto_metadata_config`: refused by name (the fork maps the body's `auto_metadata_config` before
  the `ext` merge; metadata extraction is outside Gate F).
- **V22-8:** "a document of the dataset is RUNNING or SCHEDULED" = its latest ingestion task is CREATED, RUNNING or
  STOPPING (`ingestion_service.go:1158-1176`).
- **V22-9:** F-SET-1 is "to be fixed in the lab in Gate F" (defect entry corrected).
- **F-SET-13 lab rule (decided after the F-a fix review):** the lab never deletes `raptor` as a side effect — a written
  config without a `raptor` key keeps the stored one; a `raptor` value that is sent (incl. `null` or `{}`) is stored as
  sent, exactly as the fork's merge stores it (`document_service.py:1424`). Only the fork's implicit deletion
  (`:1427-1428`) is removed. The golden's `lab_output` follows this; F-c implements it.
