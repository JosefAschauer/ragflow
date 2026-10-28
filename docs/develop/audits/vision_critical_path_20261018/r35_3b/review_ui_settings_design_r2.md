# Review r2: D24 slice A design r2 (fork dataset settings UI)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model.
Scope: `ui_settings_design.md` r2 (untracked, working tree at 441e07c25), against `review_ui_settings_design_r1.md`.
Read-only; Codex left the tree unchanged (`git status --short`: only the pre-existing untracked files). Round 2 of 2.

## Impact checked

CodeGraph is initialized. Codex ran `codegraph impact/callers/callees` for each symbol whose treatment changed and used
Serena for the `typeBits` reader CodeGraph misses. In-model: grep for literals and hook callers (web), read of the
consumers.

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `useUpdateKnowledge` (web hooks/use-knowledge-request.ts:342) | codegraph + grep | `useSaveDatasetSetting` (setting/hooks.ts:81), `useRenameDataset` (use-rename-dataset.ts:13, passes `{kb_id, name}`); mocked in setting/hooks.test.tsx. No other caller. |
| `useSaveDatasetSetting` | codegraph | settings page `index.tsx`; transforms `parser_config` to `:`-keyed entries only before the hook |
| `normalizeParserConfig` / `isPipelineParserConfig` (hooks/parser-config-utils.ts:22, :62) | codegraph | `useUpdateKnowledge` :388, `use-document-request.ts:680` |
| `useSelectParserList` | codegraph + read | lab category panel / create dialog; fork arm read (fork use-user-setting-request.tsx:127-197) |
| tenant `parser_ids` writers | grep | `service/user.go:207` (register, fork vocabulary incl. `tag:Tag`), `admin/service.go:1302` (fork vocabulary, no tag), labdata `columns.go:32`; answered by `service/tenant.go:91` |
| `forkDatasetKeys` (fork_routes.go:180) | codegraph | `GetDataset` crud.go:315, `forkDatasetResponse` :361 |
| `typeBits` / `visionRetrievalBit` | codegraph + Serena | `byID`, `providerInstance`, `EmbeddingModelID` (embedding.go:77, CodeGraph miss); forkrun vision model resolution |
| run refusals (§3 criterion) | read | `canonical_plan.py:361-427` `admission` and `:322-358` `vision_admission`; `canonical.py:28` `LOCAL_LAYOUT_PARSERS`, `:186` `requests_model_capability`; Go `forkrun/admit.go` (custom pipeline, verdict.Refused), `runner.go:172, :465` (TOC chat key) |
| write-time vision refusals | read | `fork_vision_settings.go:165-176` `decideForkVision` → `forksettings.VisionAdmission` (sparse mode/model, adaptive scope, non-ref model refused before storage) |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | design:44-45, :127; vision_sidecar/canonical_plan.py:383-385, :393-397; forkrun/runner.go:172, :465; fork components/compilation-template-form-field.tsx (used only by pages/agent/form/compilation-form) | §3 labels `toc_extraction` "(structure compile)" a run refusal. The plan admits TOC ("TOC ... is admitted"; the Go runner resolves its chat model and only refuses cloud mode without a key). `structure_compile` is `_parser_config_compilation_template_group_ids` (`compilation_template_group_id`), which has no control in the fork dataset settings form (agent pipeline only). | Drop `toc_extraction` from the note list (it is supported). Drop structure compile from slice A's notes (no dataset control), or keep it in the hard fact only. | VERIFIED |
| 2 | Medium | design:124-128; canonical_plan.py:373-377, :417-426; canonical.py:28, :186-195; fork python/configuration/common-item.tsx (layout, child chunks), components/tag-item.tsx:53 | The §3 control set is incomplete against its own criterion. Missing: `layout_recognize` other than DeepDOC/Docling (refused `parser:naive/<layout>`, e.g. MinerU, Plain Text); the child-chunk controls (`enable_children`/`children_delimiter`: a non-empty effective `children_delimiter` refuses `parent_chunks`); and the method note is mis-stated — the gate is PDF + `naive`/`general` + local layout for every document, so `naive` on a non-PDF is refused too, vision on or off. "LLM extras" covers four controls the design does not name: `auto_keywords`, `auto_questions`, metadata extraction with a schema, and `tag_kb_ids` (tag sets). Only R1 tests the notes. | Derive the list from `admission()` predicate by predicate and name the control each one reads; restate the method note as "the lab runs only General on PDFs with DeepDOC or Docling". Add shape cells: one note-shown cell per predicate group (layout, child chunks, RAPTOR, LLM extras, artifact enrichment, visual graph) plus one admitted control showing no note (TOC). | VERIFIED |
| 3 | Low | design:44, :127; canonical_plan.py:411-415; forkrun/runner.go:630, :655 | "Figure description" is listed as a control note, but its refusal reads the tenant's `img2txt_id` (default vision model) with layout DeepDOC; no dataset setting controls it. A static note under a dataset control would be wrong for tenants without an img2txt default. | Attach it to the layout control as a conditional ("DeepDOC with a tenant default image-to-text model is refused") or drop it from slice A. | VERIFIED |

r1 finding 3 is therefore only partly resolved (the criterion is stated; the set it produces is wrong in two places and
incomplete). Findings 1, 2, 4-10, 12 and 13 are resolved in the substantive text, not only in the dispositions table;
11 is moot with no settings guard.

## Verified clean

- r1 #1: §6 method options follow the fork's Python arm. Every lab tenant writer stores fork vocabulary
  (`service/user.go:207`, `admin/service.go:1302`, labdata `columns.go:32`), and `GET tenant_info` answers
  `parser_ids` (`service/tenant.go:91`), so the source holds for new tenants too. W10/W14 cover it.
- r1 #2: no backend guard on `visual_graph_enabled`; R1 pins true → false → true on the TCM copy. The one-way door is gone.
- §7 pass-through: the lab hook already spreads every non-named caller key, so removing the rebuild changes only (a) the
  `window.name` binding and (b) where normalization runs. The upstream page's `parser_config` is `:`-keyed after
  `useSaveDatasetSetting`'s transform, so `isPipelineParserConfig` already short-circuits it; the move is behaviour-neutral
  and the existing `setting/hooks.test.tsx` expectations still hold. Response handling, toast and query invalidation sit
  after `updateKb` and are unaffected. Rename sends `{kb_id, name}`: `kb_id` must keep selecting the URL and stay out of
  the body, which W5 (`{name}` only) pins. No caller relied on the hook to add avatar/permission/description/pagerank
  (they were only forwarded when passed).
- The fork's `buildDatasetUpdateRequestBody` forwards rest keys (`connectors`, `parse_type`, `pipeline_id: null`);
  `updateForkDatasetPass` consumes them (`fork_routes.go:458-461, :544-550, :597`). The goldens with the real validator
  (Verification) cover the exact body.
- Unsupported vision sparse modes/models (the fork form offers BM25 and several sparse models) and adaptive scope are
  refused at write time by `decideForkVision` (`fork_vision_settings.go:173-176`), so they never reach the run and do not
  fall under §3's "stored value" criterion; the form surfaces the server's refusal text.
- §2 `forkDatasetKeys` signature change and L1-L6; §1 one vocabulary with M1-M8; §4 sorted names and paths; §5/§8 lab
  scope stance consistent with §7 (upstream page only for a profile-less dataset; L3 stays a backend cell).
- No runtime import or mount of ragflow_p1; Go remains the mutation applier.

## Tests touched

None (plan review). Relevant existing pins: `web/src/pages/dataset/setting/hooks.test.tsx` (normalization outcome of the
upstream save), `hooks/__tests__/parser-config-utils.test.ts`, `fork_vision_settings_test.go:347`.

## Verdict

SHIP WITH FIXES. Fix §3's note list before implementation (findings 1-3); no other blocker.

## Remaining risk

- §3 note set wrong/incomplete (findings 1-3): regression introduced by r2 (new section); UI-text only, no data risk. A
  wrong note on TOC would discourage a supported setting; missing notes leave settings that refuse every later parse
  unexplained until the parse fails by name.
- Run-refused settings remain storable by design (no backend guard): pre-existing lab behaviour (F-f refuses only vision
  admission), accepted by r2 for the TCM visual-graph reason.
- Two active duplicate `jina-embeddings-v4` tenant_model rows (the vision select lists two): pre-existing, out of scope.
