# Review r1: W6 f2 gap enumeration (2026-11-20)

Reviewer: FALLBACK — in-model review (Claude); codex unusable on both accounts: default profile "You hit your spend cap"
(gpt-6.1-sol, exit 1), work profile "Your access token could not be refreshed" (exit 1).
Scope: `docs/develop/audits/w6_f2_gap_20261120/enumeration.md` (untracked, 72 lines) at head `3dd22e453`. TIER regular.

## Impact checked

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `ForkEvalHandler.StartCoverage` | `codegraph callers` | route `POST /:dataset_id/coverage` (router.go:371); calls `Runner.StartCoverage` (jobs/runner.go:191) at fork_eval.go:262; runner tests |
| `ForkEvalHandler.GetCoverage` | read + router | route `GET /:dataset_id/coverage` (router.go:372); both routes only when `r.forkEval != nil` (`SetForkEval` router.go:76; `startForkEval` server/api/fork_eval.go:74-106; POST refuses `refuseProbe` without the probe pool) |
| `finishRunAnswer` | `codegraph callers` | `GetCoverage` (fork_eval.go:330), `GetEvaluation` (:498) |
| `runningAnswer` | `codegraph callers` | `StartCoverage` (:267), `StartEvaluation` (:468) |
| coverage result/row builders | grep (literal keys) | `internal/forkeval/jobs/results.go:26-49` (row incl. `failed_queries`), `:60-123` (result incl. `unprobed`, `failed_queries`); live capture `audits/readiness_20261107/wp9_acceptance/a_cov/coverage_get.json` |
| fork readers | grep (TS) | `ragflow_p1/web/src/hooks/use-corpus-gaps.ts:18-32` (type), `pages/dataset/corpus-gaps/index.tsx:85-195` (reads) |
| `EnableAutoGenerateItem` | grep (TS) | defined `fork-profile/configuration/common-item.tsx:1658`; no renderer; anchors `__tests__/artifact-enrichment-toggle.test.ts:44, :78`, `__tests__/locale-keys.test.ts:15` |
| run refusals (G4-G6 reasons) | read | `web/src/pages/dataset/setting/fork-profile/run-refusals.ts` (codes parser, raptor, artifact_heading_prefix, visual_graph, llm_extras, parent_chunks) |

Also checked: handover `audits/handover_20261119_lab_next.md:75-82` (item 4 W6 f2: browser pass, TCM-copy save, slice C
list; item 5 GraphRAG unit) — all represented; fork `python/` vs lab `fork-profile/` file listings — every fork-only file
is covered by G6 (`tag-table/`, `tag-tabs.tsx`, `tag-word-cloud.tsx`) or the `link-data-pipeline*` correction;
`permission-form-field.tsx` is reused from `setting/` (imported by `fork-profile/general-form.tsx`).

## Findings

### F1 — Lab Go coverage answer is a superset the fork UI does not render
- UNIT/ROW: "Handover items that are stale" (coverage bullet), G3, U3.
- VERDICT: FIX.
- REASON: The enumeration says Go answers "the fork's flat shape"; Go adds an `unprobed` bucket (`summary.unprobed`,
  `buckets.unprobed`), a top-level `failed_queries` and a per-row `failed_queries` (WP9 D3 / register RC-a), which the
  fork page never reads, so a verbatim port hides every unprobed concept and the three shown counts stop summing to
  `total`.
- EVIDENCE: `internal/forkeval/jobs/results.go:47` (row `failed_queries`), `:62-69` (bucket `unprobed`), `:76`,
  `:122`; live answer `wp9_acceptance/a_cov/coverage_get.json` keys `branch_summary, buckets, done, failed_queries,
  finished_at, started_at, status, summary{absent,covered,unprobed,weak}, symbol_map, total, vocabulary_gaps`
  (envelope `code 0`, flat `data`); `wp9_design.md:287-289, :336`; register :4574-4585 (RC-a); fork page renders only
  `summary.covered/weak/absent`, `buckets.absent/weak/covered` (`corpus-gaps/index.tsx:159-187`); fork type
  `use-corpus-gaps.ts:9-29` has no `unprobed`/`failed_queries`.
- SCOPE: the stale-claims bullet and G3/U3: state the answer is the fork shape plus `unprobed`/`failed_queries`, U3
  renders the fourth bucket (lab RC-a fix reaching the UI) and its Go golden/frontend test carry it.
- VERIFIED.

### F2 — "The fork UI reads … branch_summary … vocabulary_gaps" is wrong
- UNIT/ROW: stale-claims coverage bullet.
- VERDICT: NOTE.
- REASON: Those keys are declared in the hook's TS type only; the page reads `status`, `done`, `total`, `symbol_map`,
  `error`, `summary`, `buckets` and row fields `concept`, `query`, `best_rank`, `matched`, `branch`, `branches`.
- EVIDENCE: `ragflow_p1/web/src/pages/dataset/corpus-gaps/index.tsx:85-88, :111-114, :139-166`; no hit for
  `branch_summary`/`vocabulary_gaps` in that file.
- SCOPE: bullet wording; U3 design decides whether to render them (fork parity: not rendered).
- VERIFIED.

### F3 — Slice-B deferral missing, and its recorded reason no longer holds
- UNIT/ROW: Remaining gaps table (no row).
- VERDICT: FIX.
- REASON: Slice B deferred the `artifact_enrichment_version` stamp in the document list (fork `parsing-card.tsx:47`)
  because "no lab column, no lab writer, enrichment refused at run time"; the lab now has the column and a writer, and
  enrichment is no longer a run refusal, so the item is reachable and needs a row (port, or defer with new evidence).
- EVIDENCE: `r35_3b/slice_b_design.md:150-153, :303`; `internal/entity/document.go:50` (json
  `artifact_enrichment_version`); `internal/ingestion/forkrun/enrichment.go:490-496` (`WriteVersion`);
  `fork-profile/run-refusals.ts` has no enrichment refusal (only `artifact_heading_prefix` while enrichment is on);
  fork `parsing-card.tsx:47-52`, `interfaces/database/document.ts:37`; lab `web/src`: no hit. Not checked: whether the
  lab document list response carries the field.
- SCOPE: add a G-row; check the document list answer before deciding.
- VERIFIED (column, writer, no refusal); SUSPECTED (list response).

### F4 — G7 names one of two F20 surfaces
- UNIT/ROW: G7.
- VERDICT: NOTE.
- REASON: The pipeline parse type is deferred in the settings form (slice A) and in the document chunk-method dialog
  (slice B); `link-data-pipeline*` (named only in the correction paragraph) belongs to the same row.
- EVIDENCE: `r35_3b/slice_b_design.md:304`; `ui_settings_design.md:165`.
- SCOPE: G7 text.
- VERIFIED.

### F5 — U3's dependency on U1 is not a data dependency
- UNIT/ROW: Proposed units ("U3 reads U1's outcome"; U1 failure "blocks U3").
- VERDICT: FIX.
- REASON: U3 builds a new page against R2/R3 and reads nothing U1 produces (U1 checks create/settings/chunk-method
  bodies); a dependency is drawn only where one unit reads another's output, so either drop it or name the U1 output
  U3 consumes (e.g. the Playwright harness for its own browser check).
- EVIDENCE: enumeration.md:58-66; G3 row has no relation to the settings forms.
- SCOPE: unit dependency lines.
- VERIFIED.

### F6 — U2 and U3 both edit the locale files
- UNIT/ROW: U2, U3.
- VERDICT: NOTE.
- REASON: U2 adds 13 keys to `web/src/locales/en.ts`/`zh.ts`; U3 needs `knowledgeDetails.corpusGaps` and the page's
  strings in the same files, so if U3 runs in parallel (F5) the branches collide there.
- EVIDENCE: fork sidebar `pages/dataset/sidebar/index.tsx:65`; lab `web/src/locales/en.ts` has no `corpusGaps`.
- SCOPE: unit ordering note.
- VERIFIED.

### F7 — Removing `EnableAutoGenerateItem` touches three anchors, two of them silently
- UNIT/ROW: G8, U2.
- VERDICT: FIX.
- REASON: The function is the slice end bound of two source-anchor blocks; deleting it makes `indexOf` return -1, so
  `slice(start, -1)` takes the rest of the file and both tests keep passing while covering far more source (they stop
  biting); a third reference is the `NOT_RENDERED` entry in the locale pin. The enumeration names one anchor.
- EVIDENCE: `fork-profile/__tests__/artifact-enrichment-toggle.test.ts:42-45, :76-79`; `__tests__/locale-keys.test.ts:14-17`;
  `configuration/common-item.tsx:1658`. The fork carries the same dead component
  (`ragflow_p1/.../python/configuration/common-item.tsx:1661`, no renderer).
- SCOPE: G8 and U2: list all three references; require re-pointing the two slice bounds.
- VERIFIED.

### F8 — Line evidence off in two rows
- UNIT/ROW: G5, G2.
- VERDICT: NOTE.
- REASON: Lab `compileNotSupported` throws are at `web/src/hooks/use-dataset-generate.ts:189` (generate) and `:199`
  (pause), not ~:210-215 (that is the fork hook's `isGo` branch); the OCR keys start at :85 (`ocrModeInherit`), not :93
  (RC-228 copies :93-180).
- EVIDENCE: `grep -n compileNotSupported web/src/hooks/use-dataset-generate.ts` → 189, 199; `ocr-options-form-field.tsx:85`.
- SCOPE: the two citations (RC-228's range at the next register touch).
- VERIFIED.

### F9 — G3 omits `listSymbolMaps`, which the lab already has
- UNIT/ROW: G3.
- VERDICT: NOTE.
- REASON: The fork hook also uses `listSymbolMaps` (`knowledge-service.ts:581`, outside the cited :585-594); the lab
  already has it (service :362, api `symbolMaps` :163, hook `fork-profile/components/use-symbol-maps.ts`), so U3
  reuses it instead of porting the fork's `useSymbolMaps`.
- EVIDENCE: lab `web/src/services/knowledge-service.ts:362`, `web/src/utils/api.ts:163`.
- SCOPE: G3 row, U3 design input.
- VERIFIED.

## Verified clean

- router.go: `GET /symbol_maps` :357, `GET /datasets/tags/aggregation` :366, coverage POST/GET :371-372 (under
  `forkEval`), retired `/index` comment :382-383, `compilation/status` :384; no per-dataset `/tags` route.
- GET envelope and keys `status, done, total, symbol_map, started_at, finished_at`, `{"status":"none"}`, result merged
  flat on `done`, `error` on `error` (`fork_eval.go:281-375`) match fork `coverage_api.py:266-294`
  (`out.update(job["result"])` :291); POST answer (`runningAnswer`) matches fork `{status, done, total, symbol_map}`;
  fork row keys all present in Go rows (Go adds `failed_queries`, F1). Live per WP9 deploy and acceptance.
- TCM-copy first dataset save done 2026-10-30 14:21 UTC, exactly two keys changed (ledger :1621-1624).
- WP9 routes commit `87f26315f` (ledger :1475).
- Fork: `corpus-gaps/index.tsx` 200 lines, `use-corpus-gaps.ts` 89; routes.tsx :80, :219; sidebar :66;
  knowledge-service :585-594; dataset_api.py `/index` POST :1389, tags GET :461, DELETE :478, PUT :501; common-item
  Build now :289-292, :531-533; use-dataset-generate :140 (`traceIndex`), :211 (`runIndex`).
- RC-228: exactly 13 `knowledgeConfiguration.ocr*` keys in the lab file are absent from `locales/en.ts`.
- Lab tooltip `fork-profile/configuration/common-item.tsx:500` says "use Build now"; field :495, refusal note :525.
- `fork-profile/saving-button.tsx:23` sets `pipeline_id = null` on BuiltIn.
- `link-data-source*`, `added-source-card` in `web/src/pages/dataset/setting/components/`; `graph-rag-form-fields.tsx`,
  `raptor-form-fields.tsx` in `fork-profile/components/`.
- Slice-C list (`ui_settings_design.md:99-102`, :165) and handover item 4 all have rows (G1, G3-G7); TCM-copy save is
  correctly marked done.
- G4/G5/G6 reasons still hold: `visual_graph`, `raptor` and the `parser` refusal (method ≠ naive, so `tag`) are in
  `run-refusals.ts`.
- G3 cost claim: per contract the probe retrieval runs with no reranker (`vision_sidecar/PROBE.md:47-48`; fork
  `coverage_api.py:108` `rerank_mdl=None`), so embedding (text and vision query encodes), no LLM. Worker code not read.
- Smoke harness present: `audits/w6_f1_lab_web_20261118/smoke_rc191.py`, `smoke/smoke_rc191.out`.

## Tests touched

None (document review).

## Verdict

SHIP WITH FIXES — F1, F3, F5, F7 (FIX) before U2/U3 start; F2, F4, F6, F8, F9 are notes. No unlisted plan_v2 obligation.
