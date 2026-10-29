# D24 slice B: document dialogs and chat vision panel (enumeration, 2026-10-29)

Scope from `ui_settings_design.md` "Slicing" B and handover r41. Two explorer sweeps (read-only, file:line evidence;
raw notes in the session scratchpad) plus main-agent spot checks of the load-bearing claims. Facts marked INFERRED
were not read or run directly. Fork reference: `/home/jo/rf/ragflow_p1` web/api (read-only). Enumeration only;
reviewed before a design.

## Hard facts

- Lab runs only the qdrant engine; `ForkSettingsMode()` is true for every document and dataset route. Lab DB
  snapshot 2026-10-29: 27 knowledgebases (all with `fork_dataset_profile`), 116 documents, 116
  `fork_document_config` rows, 0 orphans either side; 3 `dialog` rows.
- **Correction to handover r41** ("no document response carries the fork document config"): the document **list**
  does. `ListDocuments` (`handler/document.go:595`) calls `projectForkDocumentList` (`:712`, body `:1300-1320`),
  which replaces `parser_config` with the fork document config (`ForkDocumentConfigs`) and sets `chunk_method` to the
  fork vocabulary (`LegacyParserID`). The PATCH answer is projected too (`projectForkPatchResponse`, `:1640`,
  `:1718-1733`). `GET /documents/:id` (`GetDocumentByID`, `:125-160`; `DocumentResponse`,
  `service/document/document.go:85-108`) has no `parser_config` field. The fork web reads document keys from the list
  only (below), so the read seam exists for the list.
- Storage: `fork_document_config` (`entity/fork_profile.go:43-52`, PK `doc_id`, `parser_config` longtext). Writers:
  `dao/fork_profile.go:303` `UpdateDocumentConfig` (merge, never creates), `:272` `SnapshotDocumentConfig` on insert
  (`document_crud.go:389-409`), `fork_document_update.go:451, :505, :598`, `fork_vision_settings.go:504`.
- Document PATCH (fork mode): `handler/document.go:1630` → `UpdateForkDocument` (`fork_document_update.go:75`) →
  `UpdateDocumentReq` (vendored, `extra="ignore"`, `vision_sidecar/vendor/api/utils/validation_utils.py:697-725`) →
  `planDocumentPatch` (`forksettings/document.go:394-512`). Enrichment reset applied at `:450-463`; the fork's reset
  allowlist is `artifact_enrichment_enabled`, `artifact_enrichment_vlm_model`, `artifact_heading_prefix_enabled`
  (fork `document_service.py:1855`), other reset keys ignored.
- Document run: lab `POST /documents/ingest` (`router.go:320`, `Ingest` `document.go:1361-1389`) takes
  `enable_vision_rag` (`IngestDocumentRequest`, `service/document/document.go:229-237`); `ingestVisionToggle`
  (`fork_document_update.go:564-577`) refuses a non-bool; applied in `document_parse.go:102-106`, on the toggle-only
  path (`document_ingest.go:121-127`) and fed to admission (`document_reparse.go:31-60`). The fork's run handler
  (`document_api.py:1590-1660`) does the same. The backend admits what the fork reparse dialog sends.
- Chat: lab `PUT /chats/:id` (`router.go:331`; lab web `next-chat-service.ts:55-58`) → `updateChatREST(..., false)`
  (`chat.go:799`); with `patch=false` the request's `llm_setting` **replaces** the stored map (`chat.go:889-893`);
  only `PATCH` (`router.go:332`) merges (`mergeJSONMap`). The fork behaves the same: its PUT `update_chat`
  (`chat_api.py:912`) stores the request's `llm_setting` as sent and only PATCH (`:1002`) merges (`:1035`) (corrected
  after review r2); the fork fills `_DEFAULT_LLM_SETTING` (`chat_api.py:257-284`) on create and
  on every GET (`_apply_llm_setting_defaults` `:716-722`, `_build_chat_response` `:308-310`); the lab stores and
  answers `llm_setting` as sent (`chat.go:204-261, :1117`).
- Chat vision keys reach the sidecar from the stored `dialog` row, not from the Go frame: `canonical_answer.py:554`
  `DialogService.get_by_id` → `async_chat(dia, …)` (`:600-605`). The vendored `dialog_service.py`, `chat_api.py` and
  `rag/utils/vision_rag.py` are byte-identical to the fork (`diff -q`), so the sidecar reads the fork's key set.
  Go's delegation reads only the dataset keys `enable_vision_rag`/`visual_graph_enabled` (`forkquery/route/datasets.go:67-88`).
- `chat_fork.go:350-352` refuses every turn whose `llm_setting` has a truthy `vision_rerank_id` or
  `tenant_vision_rerank_id` (`forkanswer.RefuseVisionRerank`). Nothing refuses it at save time.

## 1. Document surfaces

| Surface | Fork (writer; body; defaults) | Lab today | Lab backend on that body |
|---|---|---|---|
| Chunk-method dialog: `vision_batch_size`, `vision_page_dpi` (shown when `enable_vision_rag`, `index.tsx:262-263`) | `components/chunk-method-dialog/index.tsx:137-138, :429, :450`; submit `:300-330` → `setDocumentParser` (`use-document-request.ts:572-625`): `chunk_method`, `parser_config = extractParserConfigExt(...)` (vision + `artifact_*` keys top level), `parser_config_reset_keys` when non-empty; PATCH `/datasets/{ds}/documents/{doc}`. Defaults 8 / 144 (`use-default-parser-values.ts:28-29`), filled only when the key is absent (`key in parserConfig`) | No vision fields. Change-parser save (`use-change-document-parser.ts:23-41` → `useSetDocumentPipelineParser`, `use-document-request.ts:644-690`) sends `parser_id`, `pipeline_id` (always, `''` allowed), `parse_type` if set, `parser_config` via `normalizeParserConfig` (`:678-680`), which keeps only `:`-keyed keys and drops every fork key silently Today every lab change-parser save on a stored document is **refused**: the dialog seeds from the projected fork config, which holds `chunk_token_num` on 116/116 rows, and `normalizeParserConfig` turns it into `GeneralChunker:SixApplesFall` (`parser-config-utils.ts:120-126`); `ParserConfig` `extra="forbid"` (`validation_utils.py:349-352, :530`) refuses it at `DocumentModelError` (`fork_document_update.go:102-104`), before `PlanDocumentPatch` (`:134`). Hazards behind that refusal: `parser_id`/`parse_type` are ignored (extra=ignore); a body with a `pipeline_id` key and no `:`-keyed config resets and purges the document (`document.go:478-489`, `fork_document_update.go:376-393, :420-440`; the fork does the same, `document_api.py:348, :382`); a non-empty `pipeline_id` is refused (`:142-143`) |
| Enrichment override (`parser_config_reset_keys`) | `pages/dataset/dataset/enrichment-override-dialog.tsx:40-85`: per key ON true / OFF false / INHERIT → reset key, for `artifact_enrichment_enabled`, `artifact_heading_prefix_enabled`; always resets `artifact_enrichment_vlm_model` (`:83`). `use-enrichment-override.ts:19-40` sends `parserId ''`, `pipelineId ''`; the fork's `useSetDocumentParser` adds `pipeline_id`/`chunk_method` only when truthy, so the body carries neither and no reset follows (review r1 #2) | Absent | Admitted (`validate.go:126-136, :426-432`; reset `document.go:450-463`) |
| Reparse dialog: `enable_vision_rag` | `reparse-dialog.tsx:50-60` default `prop ?? true`, checkbox `:102-106`, sent when the prop is defined or the value is false (`:150-160`); prop from `record.parser_config.enable_vision_rag` (`parsing-status-cell.tsx:257`); `runDocumentByIds` → POST `/documents/ingest` | `reparse-dialog.tsx:23-27`: `{delete, apply_kb}` only; `use-run-document.ts:24-26`; `document-ingest-adapter.ts:1-29` | Admitted (hard fact above) |
| Fork document readers | chunk-method dialog (`parserConfig` prop), reparse dialog, enrichment dialog `:48-53`; `parsing-card.tsx:47`, `parsing-status-cell.tsx:113` read top-level `artifact_enrichment_version` | No lab web code reads document fork keys | List answers the fork config (hard fact). `artifact_enrichment_version` is not in the lab list answer (only `forkquery/labdata/columns.go:256`) |

Stored shapes (`fork_document_config`, 116 rows; no JSON null anywhere; no `:`-keyed key):

| key | stored |
|---|---|
| `enable_vision_rag` | bool on 116 (true 96, false 20) |
| `vision_batch_size` | int on 116: 8 ×63, 1 ×30, 2 ×19, 3 ×4 |
| `vision_page_dpi` | int 144 on 116 |
| `artifact_enrichment_enabled` | absent 86, bool 30 (true 17, false 13) |
| `artifact_enrichment_vlm_model` | absent 99, string 17 |
| `artifact_heading_prefix_enabled` | absent 116 |
| `ext` | absent 85, object 31 |

Consequences for a port (slice A lesson): 53/116 documents hold a batch size other than the default 8, so the
dialog must keep the fork's fill-if-absent rule; "absent" is the only inherit state for the enrichment keys, which is
what the override's reset produces.

## 2. Chat vision panel

Fork (`pages/next-chats/chat/app-settings/`): `chat-prompt-engine.tsx:35` `VisionChatRetrievalSettings`, mounted at
`:484` under `hasVision = useSelectedDatasetsHaveVision()` (`:267`). The gate (`components/knowledge-base-item.tsx:163-180`)
reads form `kb_ids` (falls back to `dataset_ids`), fetches `useFetchDatasetsByIds`, true when any item has
`parser_config?.enable_vision_rag`. Schema: fork `llm-setting-items/next.tsx:78-~95` adds the vision keys. Submit
(`chat-settings.tsx` `onSubmit`): `removeUselessFieldsFromValues`, drops `conversation_memory_enabled`, drops
`rerank_blend_alpha` unless dirty or stored, adds `model_type`, PUT `/chats/{id}` with `llm_setting` at the top level.

| key (`llm_setting.*`) | widget | fork form default (`chat-settings.tsx:84-110`) | fork server default (`_DEFAULT_LLM_SETTING`) |
|---|---|---|---|
| vision_rrf_weights | text | '0.25,0.10,0.65' | same (INFERRED per key from `:257-284`) |
| vision_rrf_k | slider 1-1000 | 60 | |
| vision_candidate_k | slider 1-512 | 128 | |
| vision_topk | slider 1-64 | 20 | |
| vision_sparse_topk | slider 1-64 | 24 | |
| vision_rerank_id (+ clears tenant_vision_rerank_id) | ModelTreeSelect `vision_rerank` | '' | |
| vision_answer_expansion | switch | false | |
| vision_multimodal_answer | switch | false | |
| vision_rerank_min_relative | slider 0-1 step .05 | 0.85 | 0.85 (`:266`) |
| structured_citation_attribution | switch | false | |
| vision_grounding_enabled | switch | true | true (`:275`) |
| vision_grounding_id (+ clears tenant_vision_grounding_id) | ModelTreeSelect `vision` | '' | |
| vision_grounding_topk | slider 1-200 | 12 | |
| vision_grounding_budget_mode | select fixed/relevance | 'fixed' | |
| vision_grounding_regions_per_batch | 0-30 | 0 | |
| vision_grounding_parallel_batches | 1-12 | 1 | |
| vision_grounding_max_completion_tokens | 0-8192 step 64 | 2048 | |
| answer_faithfulness_check, conversation_memory_context_size | (outside the panel) | true, 8000 | yes |
| vision_grounding_request_timeout_seconds | none | — | 600 |

Per-widget line numbers in the panel body are not pinned. Fork save-time validation:
`_normalize_vision_model_pairs` (`chat_api.py:599-612`, `_normalize_model_pair` `:542-597`) resolves a name to an id
for `vision_rerank_id` (VISION_RERANK) and `vision_grounding_id` (IMAGE2TEXT) and refuses an unknown one; called on
create `:770` and update `:950, :1045`. Fork tests: `llm-setting-items/__tests__/next.test.ts` (vision keys); no fork
test renders the panel or the gate.

Lab web: `chat-prompt-engine.tsx` has no vision code; no panel, no gate hook; `LlmSettingFieldSchema`
(`llm-setting-items/next.tsx:78-86`) has no vision key; `chat-settings.tsx:60-88` defaults none.
`model-tree-select.tsx:42` (`vision_rerank_id` → `['vision_rerank']`) and `constants/knowledge.ts:109` exist (slice A).
The lab by-ids fetch (`useFetchDatasetsByIds`, `use-knowledge-request.ts:1034-1051`) is the list route, whose items
carry `fork_parser_config` (slice A), not `parser_config.enable_vision_rag`; the fork gate's field is therefore
absent in the lab answer (the lab V badge reads `fork_parser_config`, `knowledge-base-item.tsx:97`).

**Lab defect (pre-existing):** the lab chat settings form validates with `zodResolver(formSchema)`
(`chat-settings.tsx:62`) over `llm_setting: z.object(LlmSettingFieldSchema)` (`use-chat-setting-schema.tsx:77`), and
the PUT replaces the stored map. Probe (2026-10-29, node in the `ragflow_go-d24a` web install, zod 3.25.76,
`@hookform/resolvers` 3.10.0, same pins as HEAD): `zodResolver` over `{llm_setting: {temperature, vision_topk,
vision_rrf_k}}` answers `{llm_setting: {temperature}}`. So a save of the TCM chat from the lab web drops every stored
vision key (end-to-end save not run; the strip and the replace are each observed/read).

Stored shapes (`dialog`, 3 rows; no JSON null):

| row | `llm_setting` |
|---|---|
| TCM (`7e44d1a3…`, status 1) | 24 keys: the vision set above except `vision_grounding_budget_mode` and `tenant_vision_*` (absent); `vision_rerank_id` `""`; `vision_grounding_id` `"qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible"` (name form, not an id); `rerank_blend_alpha` present |
| r34-gate8-throwaway-stub (status 0) | same key set and values as TCM for the three ids |
| w2d-s33-music-throwaway | `{}` |

## 3. Impact checked

| Symbol | Tool | Reach |
|---|---|---|
| `projectForkDocumentList` | read | `ListDocuments` only |
| `planDocumentPatch` / `UpdateForkDocument` | read | the PATCH route only |
| `updateChatREST` | read | `UpdateChat` (PUT, replace), `PatchChat` (merge) |
| `useFetchDatasetsByIds` | read | lab callers not enumerated (the gate would add one) |
| `normalizeParserConfig` | slice A design | `use-knowledge-request.ts:388` (pass-through since A), `use-document-request.ts:680` |

Codegraph/Serena caller enumeration was not run for these (sweeps used direct reads); the design step repeats impact
with codegraph for every symbol it changes.

## Open for the design

1. Change-parser on fork datasets: the lab dialog's save is refused for every stored document; a port must not send
   a `pipeline_id` key (reset on presence, fork parity). Port the fork's chunk-method dialog (fork vocabulary `chunk_method`, fill-if-absent
   defaults, no `pipeline_id` key) for fork datasets, and decide what the lab pipeline dialog does there.
2. Enrichment override and reparse vision toggle: port both (backend admits both bodies; the override body carries
   no `pipeline_id`).
3. Read side: list is enough for the fork dialogs; `artifact_enrichment_version` is missing from the lab list.
4. Chat gate: read `fork_parser_config.enable_vision_rag` (lab list shape) or project `parser_config` in by-ids.
5. Chat save: add the vision keys to the schema and/or make the save merge as the fork does (PUT replaces in the lab);
   decide whether the lab GET fills `_DEFAULT_LLM_SETTING` as the fork does (form defaults differ from absent keys).
6. `vision_rerank_id`: the panel can save a value that refuses every later turn (`chat_fork.go:350-352`). The fork's
   `_normalize_model_pair` keeps the name in `vision_*_id` and writes the resolved id to `tenant_vision_*_id`
   (`chat_api.py:560-582`; empty name → `tenant_*: None`), so a stored name is the fork shape; the lab lacks the
   `tenant_vision_grounding_id` write and the existence check. A lab null rule on `llm_setting` (RC-36 pattern) would
   refuse the fork's own `None` writes.
7. The zod strip (+ PUT replace) drops 19 stored keys on a TCM save from the lab web. The fork has the same path
   (PUT replaces, same resolver) but its schema declares the panel keys, so it drops only the API-only keys
   (`rerank_window`, `citation_fallback_max`, `answer_revision_enabled`, `vision_grounding_request_timeout_seconds`):
   register RC-37 (latent, 0 of 18 production chats). The slice B chat port must keep undeclared stored keys; pin with
   a Jest test of the save body.

## Review r2 (Grok `grok-4.7`, read-only, 2026-10-29; incomplete)

The run ended on an xAI 403 (team credits or monthly spending limit) before its findings table; its progress notes
(`review_slice_b_enum_r2.md`, raw) confirmed the document path, the validator order, the
reset-on-`pipeline_id` rule, the enrichment allowlist and override body, the ingest toggle, the lab chat replace and
gate source, the fork model-pair normalizer and the budget-mode sidecar default, and contradicted one claim: the fork
PUT does not merge `llm_setting`. Verified by the main agent (`chat_api.py:912-1000`, `:1035` inside `patch_chat`,
fork `next-chat-service.ts:56-58` PUT, fork `LlmSettingFieldSchema` `next.tsx:78-110`) and applied above (hard facts,
Open 7, RC-37). No findings table, so r2 is not a complete review.

## Amendments after review r1 (`review_slice_b_enum_r1.md`, in-model fallback: codex unavailable; SHIP WITH FIXES)

All 7 findings verified by the main agent (code + DB, 2026-10-29); applied above, plus:
- (#4) Keys the sidecar reads that no panel control sets (API only): `answer_revision_enabled`, `citation_fallback_max`,
  `rerank_window`, `conversation_memory_enabled`, `vision_grounding_request_timeout_seconds`. A replacing save drops
  them as well; the chat port must keep unknown stored keys.
- (#5) `_DEFAULT_LLM_SETTING` (`chat_api.py:257-284`) matches every fork form default, has no
  `vision_grounding_budget_mode` (sidecar default `"fixed"`, `vision_rag.py:533`) and holds `rerank_blend_alpha: 0.7`;
  the GET fill (`:716-720`, absent and null) makes alpha look stored for every chat, against the form's "dirty or
  stored" rule (SUSPECTED fork inconsistency, `_coerce_optional_blend_alpha` not traced). Decide under Open 5.
- (#7) Impact (codegraph): `PlanDocumentPatch` ← `UpdateForkDocument` (`:134`) ← `UpdateDatasetDocument`
  (`handler/document.go:1618`); `updateChatREST` (`chat.go:807`) ← `UpdateChat` (PUT) / `PatchChat`;
  `projectForkDocumentList` ← `ListDocuments`; `SnapshotDocumentConfig` also written by `dao/migration.go:1390`.
  `useFetchDatasetsByIds` callers: `knowledge-base-item.tsx:69`, `use-knowledge-request.ts:1074`,
  `agent/canvas/node/retrieval-node.tsx:49`, `files/link-to-dataset-dialog.tsx:80` — a by-ids projection (Open 4)
  reaches the agent retrieval node and the file link dialog.
- Not checked (for the design): whether every stored document shape (31 with a legacy `ext`, some with
  `raptor`/`graphrag`) passes the lab validator when the ported chunk-method dialog submits it.
