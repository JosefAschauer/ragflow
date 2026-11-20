# W6 f2 gap enumeration (2026-11-20)

Plan: `audits/vision_critical_path_20261018/plan_v2.md` §W6 f2 (lines 212-218). Enumeration only, no code. It has to be
reviewed before any unit below starts.

## Hard facts (verified this session)

- Branch `spike/go-qdrant-rc1`, head `3dd22e453`. Lab web served at `127.0.0.1:13000` (`/` answers 200), build
  `dist-8c871ebcb`.
- D24 slice A (`3274618ec`, 10-28) and slice B (`b9c4011d0`, 10-30) landed the fork settings form
  (`web/src/pages/dataset/setting/fork-profile/`), the fork create body, the chunk-method dialog, the chat vision panel
  and request goldens on both halves of the wire (ledger `go_migration_execution.md` :1083-1131).
- Lab Go dataset routes: `internal/router/router.go:357-430`. Present: `GET /symbol_maps` (:357), `GET
  /datasets/tags/aggregation` (:366), `POST`/`GET /datasets/:id/coverage` (:371-372, `forkEval`, since `87f26315f`
  2026-11-11), `GET /datasets/:id/compilation/status` (:384). The `/index` routes are retired (:382-383).
- Browser automation exists: `audits/w6_f1_lab_web_20261118/smoke_rc191.py` (Playwright, headless system Chrome, lab
  account `tcm-copy@lab.invalid`, password from the secret file), PASS in `smoke/smoke_rc191.out`. The same harness
  ran RC-201/RC-226 `smoke_render.py`.

## Plan bullets against landed work

| plan_v2 §W6 f2 bullet | State | Evidence |
|---|---|---|
| Backend serves fork-shaped `POST /datasets`, `PUT /datasets/:id` | done | slice A; F-SET-4 deploy (ledger :1608-1626) |
| Port the fork settings form, `common-item`, `parser-config-utils`, chunk-method dialog | done, except slice C items below | `fork-profile/` tree; slice B |
| Backend `ParserConfig` is the source of truth; Zod follows it | done | slice A design §1-2, goldens |
| Both halves of the wire suite (Go golden + frontend payload test) | done for create, settings save, document dialog, chat save | slice A/B goldens; unit 7 G1 (`ed55cea6d`) for the upstream bodies |
| Browser pass | **open** | ledger :1096, :1131 ("no browser automation here"), now possible (hard facts) |

## Handover items that are stale

- **TCM-copy first dataset save: done.** Operator ran it 2026-10-30 14:21 UTC on the F-SET-4 binary, admitted on the
  vision path, exactly two keys changed (ledger :1621-1624). Not an open decision any more.
- **Corpus coverage "no route": no longer true.** Go serves R2/R3 (`fork_eval.go:217` `StartCoverage`, :281
  `GetCoverage`). The response is the fork's flat shape: `status, done, total, symbol_map, started_at, finished_at`, and
  on `done` the result keys merged in (`finishRunAnswer`, `fork_eval.go:359-375`; fork `coverage_api.py:280-292`
  `out.update(job["result"])`). The fork page reads `status`, `done`, `total`, `symbol_map`, `error`, `summary` and
  `buckets` (`corpus-gaps/index.tsx:85-88, :111-114, :139-166`); `branch_summary` and `vocabulary_gaps` appear only in
  the hook's type. **The Go answer is a superset:** an `unprobed` bucket (`summary.unprobed`, `buckets.unprobed`), a
  top-level `failed_queries` and a per-row `failed_queries` (WP9 D3 / RC-a; `internal/forkeval/jobs/results.go:47,
  :51-69`; live capture `audits/readiness_20261107/wp9_acceptance/a_cov/coverage_get.json`). A straight port of the
  fork page would hide every unprobed concept, and its counts would not add up to `total`.

## Remaining gaps

| # | Gap | Fork source | Lab web | Lab Go | Blocker / dependency |
|---|---|---|---|---|---|
| G1 | Browser pass of the fork forms | n/a | n/a | n/a | none: a throwaway fork dataset, create dialog → settings save → chunk-method dialog save, checked by request body and stored row |
| G2 | RC-228: 13 Docling OCR labels have no locale keys | `components/ocr-options-form-field.tsx` | `fork-profile/components/ocr-options-form-field.tsx:85-180` | n/a | none; register fix direction (en + zh keys, pin requires the key in en) |
| G3 | Corpus gaps page | `pages/dataset/corpus-gaps/index.tsx` (200 lines), `hooks/use-corpus-gaps.ts` (89), sidebar entry `pages/dataset/sidebar/index.tsx:66`, route `routes.tsx:80,219`, services `knowledge-service.ts:585-594` | absent (no page, hook or coverage service; `listSymbolMaps` and `fork-profile/components/use-symbol-maps.ts` exist and are reused) | present (R2/R3); answer is the fork shape plus the `unprobed` bucket and `failed_queries` | U3 renders the fourth bucket and the failed-query counts; a coverage run issues retrievals over the dataset (embedding calls, no LLM) — design states the cost and uses a throwaway or the TCM copy with an OK |
| G4 | "Build now" (visual graph) | `python/configuration/common-item.tsx:289-292, :531-533` → `POST /datasets/:id/index?type=visual_graph` (`dataset_api.py:1389`) | absent; field and run-refusal note present (`fork-profile/configuration/common-item.tsx` ~:495-525; the tooltip at :500 still says "use Build now") | absent (retired) | visual graph is a run refusal; no index route. Stays deferred. The tooltip names a control that does not exist (fix in G2's unit or its own) |
| G5 | GraphRAG / RAPTOR generate buttons | `python/index.tsx:178-212`, `dataset/dataset/generate-button/`, `hooks/use-dataset-generate.ts:140, :211` (`traceIndex`/`runIndex`) | form fields ported (`fork-profile/components/graph-rag-form-fields.tsx`, `raptor-form-fields.tsx`); the lab hook throws `compileNotSupported` (`web/src/hooks/use-dataset-generate.ts:189, :199`) | absent (retired; upstream replaced it with the compilation scheduler) | the GraphRAG unit (handover item 5) and D6 (no paid graph building without an OK). Stays deferred |
| G6 | Per-dataset tag table (list, rename, remove) | `python/tag-tabs.tsx`, `tag-table/`, `tag-word-cloud.tsx` → `GET/PUT/DELETE /datasets/:id/tags` (`dataset_api.py:461, :478, :501`) | absent | only the aggregation route (:366) | needs three Go routes. **Operator rule 2026-11-20: port only if it gives anything needed. It does not, now:** prod has 0 datasets with chunk method `tag` and 0 of 25 with a non-empty `tag_kb_ids` (read-only query, `rf-mysql-1`); the lab refuses both a `tag` run and a non-empty `tag_kb_ids` (`fork-profile/run-refusals.ts:54-76`), so the table could only list nothing; upstream Go does not serve the routes either (the web's `api.ts:253-258` entries have no Go handler). Deferred, tied to the unit that admits tag sets in the lab |
| G7 | Pipeline parse type (F20) in the settings form and the document chunk-method dialog (`slice_b_design.md:304`), with `link-data-pipeline*` (`ui_settings_design.md:165`) | `python/index.tsx:167-168, :215-218`, `@/components/data-pipeline-select` | built-in only by design; `fork-profile/saving-button.tsx:23` sends `pipeline_id: null` | n/a | slice A F20; stays deferred |
| G8 | `EnableAutoGenerateItem` dead code (`fork-profile/configuration/common-item.tsx:1658`, never rendered; same in the fork, `common-item.tsx:1661`) | — | lab web | — | three test references: it is the end marker of two source-anchor slices (`artifact-enrichment-toggle.test.ts:44, :78`; deleting it makes `indexOf` -1, so both slices run to end of file and the tests keep passing but stop biting) and a `NOT_RENDERED` entry in `locale-keys.test.ts:15`. U2 moves both slice end markers to the next rendered export and drops the `NOT_RENDERED` entry |
| G9 | `artifact_enrichment_version` stamp on the document card (fork `parsing-card.tsx:47`, `parsing-status-cell.tsx:113`), deferred in slice B because there was no column, no writer and enrichment was refused | fork document list | absent | column `entity/document.go:50`, writer `forkrun/enrichment.go:490-496`; enrichment is no longer a run refusal (`fork-profile/run-refusals.ts`) | the slice B reason no longer holds. First check whether the lab document list answers the field (not checked); then a small unit or a fold into U3 |

Correction to the inventory agent: `link-data-source*` and `added-source-card` are ported (`web/src/pages/dataset/
setting/components/`); `link-data-pipeline*` is not (slice A, C).

## Proposed units (each with its own design or check, reviewed before code)

1. **U1 browser pass (G1).** Evidence only, no code. Playwright script beside `smoke_rc191.py`, throwaway fork dataset,
   deleted afterwards. Failure state: a body or row mismatch becomes a register entry and blocks U3.
2. **U2 locale and dead-text cleanup (G2, G8, G4 tooltip).** Lab web only, regular-tier review. Prod gets the RC-228
   steps by message.
3. **U3 corpus gaps page (G3).** Design first: the page, sidebar entry, hook and services against the Go R2/R3 shapes; a
   frontend payload test plus one Go golden of the GET answer. Complex-tier review (wire crossing), as plan_v2 says.
4. **G9 enrichment stamp:** list-response check first, then sized.
5. **Deferred by name:** G4, G5 (GraphRAG unit, D6), G7 (F20), G6 (with tag-set admission).

No unit reads another's output. U1 can run any time. U2 and U3 both edit `web/src/locales/en.ts` and `zh.ts` (the
OCR keys; `knowledgeDetails.corpusGaps` and the page strings), so U3 branches after U2 merges to avoid a conflict there,
not because of a data dependency. G9 starts with its list-response check.

## Not verified

- The exact fork generate-button type strings (`TraceTypeMap`) were not read; they matter only when G5 is reopened.
- Whether any lab chunk carries `tag_kwd` (G6).
- Whether the lab document list answers `artifact_enrichment_version` (G9).

## Review

r1 (`review_enum_r1.md`, in-model fallback: Codex spend cap on the default account, token refresh on the work
account): SHIP WITH FIXES. F1, F3, F5, F7 verified against the code and applied; notes F2, F4, F8, F9 applied; F6 is
the ordering note under the units.

r2 (Grok `grok-4.7`, read-only, independent; `review_grok_r2.out`, operator rule 2026-11-20 replaces the in-model
fallback): SHIP WITH FIXES. Verified and applied:
- FIX: U2 must include U1's F1 (`knowledgeDetails.chunkMethod`, raw dialog title; prod en `:529` / zh `:469`) and
  widen the locale pin to `pages/dataset/dataset/fork-profile/`. Taken into `u2_design.md`.
- G1 is done: U1 PASS (`u1_browser/README.md`).
- G3 citations: per-row `failed_queries` `internal/forkeval/jobs/results.go:47`, the `unprobed` arm `:64-65`, summary
  and buckets `:77-86`, top-level `failed_queries` `:122`; `StartCoverage` is `fork_eval.go:218` (`:217` is its
  comment). Fork page: status/summary/buckets `:111-114`, `symbol_map` `:139`, `done`/`total` `:152`, counts
  `:159-160`, `error` `:165-166` (`:85-88` is the row's `branches`).
- G8: the toggle slice (`artifact-enrichment-toggle.test.ts:44`) runs across `HeadingPrefixToggle` (`common-item.tsx:
  1496`, switch `:1520`), so its `checked={!!field.value}` assertion is not isolated today (verified: the pattern is
  at `:1476` and `:1520`). U2 ends it at `export function HeadingPrefixToggle`; the VLM slice (`:78`) ends at
  `export function ImageContextWindow`.
- G9 answered: the lab document list does not carry `artifact_enrichment_version` (`DocumentListItem`,
  `mapDocumentListItem` and `projectForkDocumentList` never set it; verified, the handler has no reference). A stamp
  needs a Go list field plus the web; not a web-only fold into U3.
- Noted, no unit: the fork's dataset evaluation page (`sidebar/index.tsx:69-73`, `routes.tsx:81, :223`) is absent in
  the lab while Go serves the routes (`router.go:373-377`); outside the f2 slice C list. G6 `api.ts:254` is the
  aggregation URL, which Go serves; the three per-dataset tag routes are the missing ones.
