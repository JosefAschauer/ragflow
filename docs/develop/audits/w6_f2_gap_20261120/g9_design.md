# G9 design: artifact-grouping stamp on the lab document list

Gap G9 of `enumeration.md` (`:56`, answered `:101`). Base `spike/go-qdrant-rc1` @ `212a44a7e`.

- r1: gpt-6.2-sol design review, SHIP WITH FIXES (`review_g9_design_r1.md`).
- r2: this revision. It applies F1-F5; the per-finding notes are in §7.

## 1. Hard facts (verified this session)

- The fork's Python list always sends the column: `document_service.py:374` selects
  `artifact_enrichment_version` (NULL, "" or a version).
- The fork web (`943f438c0`) has a three-state contract, `utils.ts:10` `artifactGroupingStamp`:
  - key absent → `hidden`;
  - null or blank (trimmed) → `not_run`;
  - non-blank string → `done`.
  The stamp is rendered by the files-view mark `ArtifactGroupingMark` (`parsing-status-cell.tsx:111-145`), placed
  first in the `showParse` block (`:194`). Supporting pieces:
  - type field, `interfaces/database/document.ts:37`;
  - five en keys under `knowledgeDetails.*`, `en.ts:539-544`; prod has no zh values for them.
  - parse-details line: `parsing-card.tsx:46-76` adds one to `PopoverContent`. Nothing renders `PopoverContent`,
    neither in the fork nor in the lab (lab `parsing-card.tsx:23` is its only definition). The status click opens
    `ProcessLogModal`.
  - polling clause, `use-document-request.ts:197-212`. It polls while a DONE document has an explicit per-document
    `artifact_enrichment_enabled: true` and an empty stamp. It has no view of the enrichment row, so a failed,
    refused or abandoned row polls every 5 s indefinitely (§6, RC-235).
- Lab Go list:
  - `ListDocuments` (`handler/document.go:608`, routes `router.go:313` and `:425`) → `ListByKBIDWithOptions`
    (`dao/document.go:214`), which selects `document.*` (`:227`).
  - The column is read, but `entity.DocumentListItem` (`entity/document.go:55`) has no field, and
    `mapDocumentListItem` (`handler/document.go:1295`) never emits the key.
- Callers:
  - `mapDocumentListItem` has a second caller, `mcp_retrieval.go:153`, which copies a fixed field list.
  - `projectForkDocumentList` (`:1361`) has one caller (`:717`). It is a no-op off fork-profile datasets
    (`ForkDocumentConfigs` → `forkprofile.Any`).
- Writers: the stamp is written by `WriteVersion` (`forkrun/enrichment.go:490-496`; callers `forkrun/enrich.go:209`,
  `forkindex/enrichment.go:584`) during the attempt. `ingestion_task_service.go:345` clears it to "" on a parse start.
- Enrichment rows:
  - They live in `task` with `task_type = "artifact_enrichment"` (`forkrun/enrichment.go:30`).
  - Queued is `progress 0`, claimed is `0.01` (`enrichment_run.go:55, :143`), terminal is `1` or `-1`, and waiting
    is `-1` (`enrich_failure.go:303`).
  - The in-flight band is `progress >= 0 AND progress < 1`, the same as the stale sweep (`enrichment.go:582`).
- `has_active_tasks`:
  - Go: `HasActiveIngestionTasks` (`service/document/document_active.go:13`) → `CountActiveByDatasetID`
    (`dao/ingestion_task.go:291`), which counts `ingestion_task` only.
  - Web: its one reader is the list polling (`hooks/use-document-request.ts:230`).
  - Lab web has none of the stamp code.
- The DAO tests run on sqlite with `AutoMigrate` of the entities (`dao/task_test.go:35-52`,
  `dao/document_test.go:38`).
- The locale pin (`setting/fork-profile/__tests__/locale-keys.test.ts`) scans `dataset/dataset/fork-profile`
  recursively for literal `t('…')` keys. It requires every key in en and holds zh gaps at a recorded ratchet (RC-231).

## 2. Decisions

1. **The Go list answers the key on fork-profile datasets only.**
   - On a fork-profile dataset the value is the stored column: NULL → JSON `null`, `""` stays `""`, a version stays
     the version, as in the Python list.
   - On other datasets the key is absent (`hidden`). They have no enrichment writer, so "Not grouped" there would be
     false.
2. **Polling follows the enrichment row, not the stamp (r1 F2).**
   - `has_active_tasks` also counts the dataset's in-flight enrichment rows. The existing web clause
     (`has_active_tasks || processing`) then keeps the list polling until the row leaves the in-flight band.
   - The stamp is written during the attempt, before the row turns terminal, so the last poll sees it.
   - A failed, refused, waiting or abandoned row stops the polling.
   - The fork's stamp-based clause is not ported.
3. **No parse-details line (r1 F1).** Its only host, `PopoverContent`, is dead code. The mark's tooltip already
   carries the version.

## 3. Units

### U-go: list field and active count (Go)

- `entity.DocumentListItem`: add `ArtifactEnrichmentVersion *string`, with
  `gorm:"column:artifact_enrichment_version" json:"-"`.
- `ListDocuments` collects `id → doc.ArtifactEnrichmentVersion` while it maps the rows.
- `projectForkDocumentList` gains that map as a parameter. In the fork branch it sets
  `doc["artifact_enrichment_version"]` to the value. A missing or nil value marshals as JSON `null`, as
  `latest_ingestion_event` already does (`:1320`). Go-side tests check the result after a JSON round trip, never
  `== nil` on the map value.
- `dao.TaskDAO.CountActiveEnrichmentByDatasetID(ctx, db, datasetID)`:
  - counts `task` rows with `task_type = 'artifact_enrichment' AND progress >= 0 AND progress < 1`;
  - restricted to `doc_id IN (SELECT id FROM document WHERE kb_id = ?)`;
  - the task-type literal is a dao constant whose value equals `forkrun.EnrichmentTaskType`, pinned by a test in
    `forkrun`. dao does not import forkrun.
- `HasActiveIngestionTasks` returns true when either count is > 0, and returns either count's error. Its doc comment
  names both sources.
- `ListDocuments` calls `HasActiveIngestionTasks` **before** it reads the documents (r2 R2-1). Otherwise a run that
  stamps and then turns terminal between the two reads answers an empty stamp with `has_active_tasks: false`, and the
  polling stops on "Not grouped".
  - Code review r1 F1: an early count alone misses work queued during the read (an off-page parse). So when the first
    check says false, `ListDocuments` checks again after the read and ORs the two answers.
  - Not acceptable: counting enrichment early and ingestion late. The enrichment row is created while the ingestion
    task is still RUNNING, so that split reopens the R2-1 gap.
- Failure states:
  - A count error keeps today's behaviour: the handler logs and answers `true`, so polling continues (`:723-728`).
  - A missing id in the version map yields `null` (not_run), never `done`.

### U-web: mark (web; can run in parallel with U-go)

- New `pages/dataset/dataset/fork-profile/artifact-grouping.tsx`, inside the locale-pin root:
  - `artifactGroupingStamp` (the fork's three-state helper, with `trim()`);
  - `ArtifactGroupingMark` (`data-testid="ds-file-artifact-grouping-status"`, `data-state={stamp}`; uses the lab's
    `RAGFlowTooltip`).
- `parsing-status-cell.tsx`: the mark goes first in the `showParse` block, as in the fork.
- `interfaces/database/document.ts`: `artifact_enrichment_version?: string | null`.
- Locales: four en keys with prod's values: `knowledgeDetails.artifactGroupingDone`, `…NotRun`, `…Version` and
  `…NotRunTip`. The fork's fifth key, `artifactGrouping`, labels only the dropped details line and is not added. The
  zh ratchet grows by 4 (RC-231).
- Failure state: when the list has no key, the stamp is `hidden`. A Go rollback leaves the page as it is today.

## 4. Pins (one per input cell)

| # | Layer | Input | Expect |
|---|---|---|---|
| P1 | Go handler | fork dataset, column NULL | key present (comma-ok after a JSON round trip), value `null` |
| P2 | Go handler | fork dataset, column "" | key present, `""` |
| P3 | Go handler | fork dataset, column "v1" | `"v1"` |
| P4 | Go handler | non-fork dataset, column "v1" | key absent |
| P5 | Go handler | `mapDocumentListItem` alone (MCP path) | key absent |
| P6 | Go DAO, sqlite | three listed documents with column NULL / "" / "v1" | `ListByKBIDWithOptions` scans nil / "" / "v1" into the item |
| P7 | Go DAO, sqlite | enrichment rows in the dataset: 0 published, 0 unpublished, 0.01, 0.99 | count 4 |
| P8 | Go DAO, sqlite | enrichment rows at 1, -1 (waiting) and -1 (failed); a 0-progress row with an empty task_type; a 0-progress enrichment row of another dataset's document | count 0 |
| P9 | Go service | ingestion count 0 and enrichment count 1 / ingestion 1 and enrichment 0 / both 0 / enrichment count errors | true / true / false / error returned (the handler then answers true) |
| P9b | Go handler | fake service records call order | active check before list read |
| P10 | Go forkrun | dao constant | equals `forkrun.EnrichmentTaskType` |
| P11 | Jest helper | undefined / null / "" / "  " / "v1" | hidden / not_run / not_run / not_run / done |
| P12 | Jest cell | key absent / null / "" / "  " / "v1" | no mark / "Not grouped" / "Not grouped" / "Not grouped" / "Grouped" with the version in the tooltip |
| P13 | Jest cell | virtual document with "v1" | no mark (outside `showParse`) |
| P14 | locale pin | new file in root | en resolves the 4 keys; the zh ratchet equals the recorded list |

Mutations, each must fail a pin:
- set the key unconditionally in `mapDocumentListItem` (P4, P5);
- drop the fork branch's set (P1-P3);
- wrong gorm column (P6);
- each bound of the progress band, and the task-type filter (P7, P8);
- drop the kb restriction (P8);
- drop the enrichment OR, and swallow the enrichment count's error (P9);
- move the active check after the list read (P9b);
- count only published rows (P7);
- have the cell test the raw string instead of the helper (P12, whitespace);
- swap `hidden`/`not_run` and drop `trim()` (P11);
- render the mark outside `showParse` (P13).

## 5. Verification and deploy

- Go:
  - run `docker/go-lab-test.sh` package-scoped (`internal/handler`, `internal/dao`, `internal/service/document`,
    `internal/ingestion/forkrun`);
  - build with `bash build.sh --go`, run the api `--help`, and check `ld.lld`;
  - lab deploy: recreate the api container only. First run the preflight that counts running `artifact_enrichment`
    task rows.
- Web: Jest suites, tsc against the recorded baseline (to be re-measured before the change), oxfmt/oxlint, then a web
  dist deploy.
- Live smoke:
  - the list on a fork-profile test dataset carries the key with the stored value (cross-checked by SELECT);
  - a non-fork dataset carries no key;
  - the browser shows the mark;
  - `has_active_tasks` is true while an enrichment row is in flight, if one can be observed without a paid run
    (otherwise the DAO pins stand in for it).

## 6. Out of scope and recorded limits

- PATCH and GET-by-id responses do not carry the stamp. The web never merges them into list rows.
- Once the polling has stopped, a row re-queued later by the sweep (waiting → queued) is not picked up until the page
  is reloaded or re-polled for another reason. This is the same limit as for ingestion tasks created elsewhere.
- Ending the poll depends on a consumer working the row (r2 R2-2). This is the same limit as an ingestion task with
  no worker.
  - A claimed row stuck at 0.01 goes to -1 through `sweepStale` after `EnrichmentStaleAfter`
    (`enrichment.go:578-585`, `:717-740`).
  - A queued row at 0 is not ended by the sweep:
    - published and never claimed: it is re-sent, and progress stays 0 (`:772-781`);
    - unpublished while publishing keeps failing: it stays at 0 (`:413`).
  - The sweep runs inside the ingestor (`service/fork_enrichment.go:265-290`), so while the ingestor is down such a
    row keeps `has_active_tasks` true and the list keeps polling. That is the intended signal: work is still queued.
- RC-235 (new, fork web, prod): the stamp-based polling clause polls indefinitely on a terminal non-done enrichment
  row (r1 F2). Production only; the lab does not port the clause.

## 7. r1 findings

- F1: the details line was dropped (§2.3).
- F2: polling follows the row (§2.2, P7-P9); RC-235 was filed.
- F3: P6 is a real sqlite scan.
- F4: no longer applies to the polling clause; P11 and P12 cover null, "" and whitespace.
- F5: the null wording and the P1 shape were fixed.

r2 (gpt-6.2-sol, final round, SHIP WITH FIXES, `review_g9_design_r2.md`):
- R2-1: the active check runs before the list read; pinned by P9b.
- R2-2: §6 now records that ending the poll depends on a consumer.
- R2-3: P7 has an unpublished row, P9 an error case, P12 a whitespace case.
- R2-4: the RC-235 text was corrected.

Remaining risk: none from the design. Pre-existing: queue redelivery behaviour, prod RC-235, and a row re-queued
after polling has stopped, which is not noticed until the next poll.
