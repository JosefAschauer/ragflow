# W6 f2 U1: browser pass of the fork dataset forms (2026-11-20)

Unit U1 of `../enumeration.md` (gap G1). Evidence only: no code change, no deploy. Lab web `dist-8c871ebcb` at
`127.0.0.1:13000` (`/` 200).

**Verdict: PASS, with one lab defect found (F1, folded into U2).** The three fork writers send the expected bodies,
the lab admits them, and the stored rows carry the change. The browser showed one raw locale key that no pin covered.

## Harness

`smoke_f2.py` (Playwright, headless system Chrome, account `tcm-copy@lab.invalid`, password from the secret file).
Run with `/usr/bin/python3 -B` (Playwright is in the user site, which `-I` hides). Modes: `run <dir>` and
`delete <dir>`. Evidence is in `smoke/`: screenshots per step, `writes.json` (every API write: body, status, answer;
the login request is not captured), `ids.json`, `rows.txt` (read-only SELECTs), `delete.json`, `after_delete.txt`.

Harness deviation: the lab account has a default chat model only (`GET /models/default` answers one `chat` entry), so
upstream's empty-model warning, a blocking modal, opens over the create dialog. That is correct upstream behaviour
for this account, not a defect. The script adds an embedding entry (`jinaai/jina-embeddings-v4`, instance `default`,
HuggingFace) to this browser context's copy of that GET answer only. The account was not changed. The dialog's
embedding select resolved the value from the account's own model list (`smoke/1_create_dialog.png`).

## Steps and results

| Step | Request (captured) | Lab answer | Stored row (read-only SELECT) |
|---|---|---|---|
| 1. Create dialog, fork kind preselected, chunk method General | `POST /datasets?dataset_kind=fork` `{name, embedding_model, chunk_method: "naive"}`; key set = golden `fork_settings_create.json` | code 0 | `knowledgebase.parser_id` `general`, `embd_id` the jina value, `pipeline_id` NULL; `fork_dataset_profile.profile` `fork-python-v1` |
| 2. Settings form: chunk size 512 → 513, Save (no documents yet, so no apply dialog) | `PUT /datasets/<id>`, top keys `chunk_method, connectors, embedding_model, language, name, pagerank, parser_config, permission, pipeline_id: null`; 36 `parser_config` keys, `chunk_token_num` 513 | code 0, toast "Updated" | profile `chunk_token_num` 513, `vision_adaptive_scope` false, `settings_generation` 1 |
| 3. Upload one `u1.txt` (API, no parse); document dialog shows 513 (the snapshot took the dataset value); 513 → 514, Save | `PATCH /datasets/<id>/documents/<doc>` `{chunk_method: "naive", parser_config}` (14 keys, `chunk_token_num` 514); no `pipeline_id`, `parser_id` or `parse_type` | code 0 | `fork_document_config.chunk_token_num` 514; document `pipeline_id` NULL, progress 0, not reset |
| 4. Delete | `DELETE /datasets` | code 0, success 1 | knowledgebase, profile, document, fork document config: 0 rows |

Body against the shared update goldens (`internal/service/dataset/testdata/fork_settings_update_{vision,book}.json`):
the same keys, except `avatar` and `description` (top level) and the vision fixture's `artifact_enrichment_enabled`.
All three are unset on a fresh dataset, and the request builder (`fork-profile/request-body.ts`) passes undefined
values through, so `JSON.stringify` drops them. These differences come from the fixtures; they are not a body defect.

Iterations: four throwaways were created while the script was fixed (a modal, a route name, a capture race, a field
target). Each was deleted with `delete` (code 0). `after_delete.txt` counts 0 rows for every `w6f2-u1-throwaway-%`
name. An early capture held the encrypted login body. That file was deleted before this record, and the script no
longer captures `/auth/`.

## F1: the document chunk-method dialog title is a raw key (lab only)

`smoke/3_chunk_method_dialog.png`: the title reads `knowledgeDetails.chunkMethod`
(`web/src/pages/dataset/dataset/fork-profile/chunk-method-dialog/index.tsx:335`). Upstream #21408 (`4cb2e5abf`,
"chunk method -> parsing mode") removed the key from the lab locales. Prod still has it (`ragflow_p1`
`web/src/locales/en.ts:529` `chunkMethod: 'Chunking method'`, `zh.ts:469` `'切片方法'`, both in `knowledgeDetails`),
so this is not a production bug and not a register entry.

The RC-225 pin (`setting/fork-profile/__tests__/locale-keys.test.ts`) did not catch it because it scans only
`setting/fork-profile/{configuration,components}`. The same resolver, run once over all of
`pages/dataset/setting/fork-profile/`, `pages/dataset/dataset/fork-profile/` and `pages/datasets/` (scratch script,
test files excluded), finds two keys: this one, and `knowledgeConfiguration.enableAutoGenerateTip`, which is already
on the `NOT_RENDERED` list and goes away with `EnableAutoGenerateItem` in U2. Text with a string default (the RC-228
OCR labels) is out of that resolver's reach by design.

Fold into U2: add `knowledgeDetails.chunkMethod` to en/zh with prod's values, and widen the pin to the document
dialog tree (`pages/dataset/dataset/fork-profile/`) and the top-level files of `setting/fork-profile/`.

## Not verified

- The apply-parser-settings dialog on a fork dataset that holds documents (the settings save ran before the upload).
  RC-191 covered that dialog on an upstream dataset (`../../w6_f1_lab_web_20261118/`).
- Any parse run: nothing was parsed, and no embedding or LLM call was made.
