# RC-650 X2b cell table (lead, 2026-12-13, session 13zc): alteration eligibility of a fork dataset

Terra r1 (`rc650_x2b_cell_table_review_terra_r1.md`, APPROVE WITH CHANGES, F1-F7) verified by the lead and folded.

Source: `rc650_fix_design_20261213.md` `### X2` (the `service.go:1518` bullet and pin P2.4). X2 itself merged
(`forkprofile.ReadCompileBinding`); X2b is its remaining consumer, deferred until after X9 (ledger 13t). Class: RC-650 is
A. Read at spike `f879595af8` (worktree `/home/jo/rf/ragflow_go-rc650x7`, same HEAD; X2b gets its own worktree).

## Facts (lead-read)

- `GetWikiAlteration` (`service/datasetartifact/service.go:1450`) collects `involved` from merged wiki pages on
  `compiledSearchEngine()` (the view since X1a), loads the dataset's documents from the DB, and for each document
  whose status is not `"0"` asks `wikiTemplateEligible(ctx, tenantID, doc.ParserConfig, pipelineID, canvasByID)`
  (`:1515-1531`). The result is `Removed`/`NewlyUploaded` by set difference.
- `wikiTemplateEligible` (`:1554-1567`) reads only upstream shapes: `compilation_template_id`,
  `compilation_template_group_id`, `compilation_template_group_ids` in the document's `parser_config` column, then the
  pipeline canvas DSL (recursively, so a nested upstream key also counts; the singular group key is read at `:1605`).
  A fork document keeps its binding in `fork_document_config` (or the dataset profile), so a fork document is
  eligible only by an accidental upstream key in its `parser_config` column, never by its binding. Every compiled fork document then counts as
  `Removed` once X5 compiles it.
- `forkprofile.ReadCompileBinding(ctx, db, tenantID, kbID, docID)` (`forkprofile/compile_binding.go:38-74`): fork mode off
  or no profile → zero binding, nil; else the effective config (document fork row, else profile) →
  `forksettings.TemplateGroupIDs` → valid groups of the tenant (`groupQuery`) → their valid templates in creation order
  (`templatesQuery`, **no tenant filter on the template**, `:107-111`), deduplicated. A document fork row that exists
  wins even when it has no groups (`:50-53`; X2 pin `compile_binding_test.go:102`). A DB error returns the zero
  binding and the error. It reads `Of`, the fork row and the group/template queries per call.
- **Kind rule of the compile** (Terra r1 F1): X5 compiles by the template's `Kind` column
  (`knowledge_compiler_wiring.go:818-829` → `component.go:162` `KindToVariant(spec.Kind)`), not by `config.kind`.
- `templateKind(template)` (`service.go:1662-1667`): `config.kind`, else `Kind`, lower-cased. A template is a wiki
  template when this is `"wiki"`.
- The two upstream-only keys are ignored on a fork document (X2 page). Fork documents with a pipeline id are refused
  before a run (delta F6), so the canvas path does not apply to them.

## Production changes (the only ones)

| Id | Site | Change |
|---|---|---|
| C1 | `forkprofile/compile_binding.go` | new `ReadCompileBindings(ctx, db, tenantID, kbID string, docIDs []string) (map[string]CompileBinding, error)` (Terra r1 F7: no N+1): `Of` once; the documents' fork rows in one query; `resolveTemplateIDs` once per distinct group-id list (map cache); the same effective-config rule. `ReadCompileBinding` becomes its one-document call (one implementation; X2's pins stay green) |
| C2 | `GetWikiAlteration` | `forkprofile.Of(ctx, dao.DB, datasetID)` once before the document loop (error → return). Fork profile: `ReadCompileBindings` for the enabled documents (error → return, `BINDING-READ-FAILED`); then one query loads the union of the template ids (`id IN ? AND tenant_id = ? AND status = valid`; the tenant filter is the real one, `templatesQuery` has none). A document is eligible iff one of its ids loads and its **`Kind` column**, trimmed and lower-cased, is `"wiki"` (the compile's rule, F1; not `templateKind`). No profile (or fork mode off): today's `wikiTemplateEligible` path, unchanged |

`wikiTemplateEligible` and `valueHasWikiTemplate` stay for non-fork datasets. New exported API: `ReadCompileBindings` only.

## Failure states

- `BINDING-READ-FAILED`: the profile read, a binding read or the template load fails; `GetWikiAlteration` returns the
  error (the alteration request fails, nothing is written; it is a read route).

## Pins (unit, `bash build.sh --test ./internal/service/datasetartifact/...`, SQLite fixtures, fork mode on)

| Pin | Input shape | Asserted outcome | Mutant |
|---|---|---|---|
| P2b.1 | fork dataset, enabled document bound to a group holding a valid `wiki` template, not involved | in `NewlyUploaded` | ignore the binding (today's path) |
| P2b.1i | same document, already involved (a merged wiki page lists it) | in neither `Removed` nor `NewlyUploaded` (the defect today) | today's path (it lands in `Removed`) |
| P2b.1r | involved document whose fork row is now unbound | in `Removed` | treat any profile as bound |
| P2b.2 | bound only to a non-wiki template (`tree`) | not eligible | drop the kind check |
| P2b.2m | bound to wiki + tree templates, both orders of creation | eligible | check only the first template |
| P2b.2k | template with `Kind` `wiki` and `config.kind` `tree`, and the converse | eligible / not eligible by `Kind` | use `templateKind` (config first) |
| P2b.3 | no fork row, profile without groups | not eligible | treat any profile as bound |
| P2b.4 | disabled document (status `"0"`) bound to a wiki template | not eligible | skip the status check on the fork path |
| P2b.5a | no fork row, profile binding a wiki group | eligible (profile fallback) | read only the document row |
| P2b.5b | fork row without groups (or with an invalid group), profile binding a wiki group | not eligible (the row wins) | fall back to the profile when the row has no groups |
| P2b.6t | valid local group holding a wiki template of **another tenant** | not eligible | drop the tenant filter of the union load |
| P2b.6s | wiki template with invalid status | not eligible (control only: the binding already filters status, no mutant) | — |
| P2b.7 | fork document whose `parser_config` column carries an upstream wiki `compilation_template_id`, fork row unbound | not eligible | fall back to `wikiTemplateEligible` on the fork path |
| P2b.8p / .8b / .8u | a failing hook at exactly one read: the profile read / the bindings read / the union template load (the document list succeeds) | error returned, each | swallow that read's error |
| P2b.9 | non-fork dataset, upstream wiki `compilation_template_id` | eligible, as today (control) | route non-fork through the fork path |
| P2b.9f | fork mode off, profile row present, upstream wiki key | eligible by the upstream path | ignore `forkmode` |
| P2b.10 | `ReadCompileBindings` vs `ReadCompileBinding` on X2's P2.1 cells | same binding per document; group queries once per distinct list (query counter) | per-document resolution |

Existing `GetWikiAlteration` tests re-run, expected green.

## Impact checked

`codegraph callers GetWikiAlteration`: one production caller, the handler `GetArtifactAlteration`
(`handler/dataset_artifact.go:390`), plus 12 tests in `service_wiki_alteration_test.go`. `codegraph callers
ReadCompileBinding`: `CompileForkDocument` (`ingestion/task/fork_compile_run.go:86`, X5) and its MySQL pin; X2b adds
one read-only caller; `ReadCompileBinding` keeps its signature and behaviour (X2's pins and X5's caller unchanged). No writer is reached; no guard is added to a write path.
