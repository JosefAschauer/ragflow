# Lab `tenant` masking: 18 vs 4 columns (2026-11-06, read-only)

Open item from `handover_r65_after_r36.md`, "Open from r36". **Verdict: not schema drift. Closed.**

- The masked columns are the fork-model `tenant` columns that the lab `tenant` table lacks. `narrow_models`
  (`vision_sidecar/canonical_answer.py:168-195`) masks a fork column when the lab information_schema has no such column
  (read at runtime, `:293`).
- r35 masked only the 4 vision columns (`revendor_r35/gate8/tcm13/main/step0_summary.txt:11`).
- r36 also masks the 14 default-model columns. Upstream's migration `migrateTenantDefaultModels`
  (`internal/dao/tenant_default_models_migration.go:79-146`, commit `e4ab718ca`, which came in with the rc3 rebase)
  copies them to `user_tenant` and removes them from `tenant`. This is upstream design (defaults per membership), not
  drift. The sidecar answers those 14 from `tenant_defaults` (`canonical_answer.py:59-61`, `TENANT_DEFAULT_COLUMNS`);
  the 4 vision columns stay plain `MaskedColumn`.
- The lab `tenant` table has 12 columns and matches the Go `Tenant` entity exactly (`internal/entity/tenant.go:20`).
- The vendored and production `Tenant` models are byte-identical at `db_models.py:1141-1165`. Production has no
  `invite_enabled` or `role_id`, which are upstream Go additions and not among the 18.

| Columns | Lab DB | Go entity | Vendored model | Prod model |
|---|---|---|---|---|
| id, name, public_key, parser_ids, credit, status, timestamps | yes | yes | yes | yes |
| invite_enabled, role_id | yes | yes | — | no |
| llm_id, embd_id, asr_id, img2txt_id, rerank_id, tts_id, ocr_id and their `tenant_*_id` (14) | no (moved to `user_tenant`) | no | yes | yes |
| vision_retrieval_id, vision_rerank_id, tenant_vision_retrieval_id, tenant_vision_rerank_id (4) | no | no | yes | yes |

Not checked: the vendored model's tail (from line 1166), the base-class columns, and the production database itself
(only the model was read). Separate and still open: the r36 `structure_published` masking (O2 in `revendor_r36.md`).
