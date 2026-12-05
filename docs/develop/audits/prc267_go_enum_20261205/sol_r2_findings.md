# P-RC267 Go enumeration r2: sol review findings (round 2 of 2, cap)

Reviewer: codex gpt-6.2-sol (profile: default)

Codex app binary 0.174.0, read-only sandbox, exit 0; `git status --short` unchanged afterwards (only the pre-existing
`M AGENTS.md`, `?? .codegraph/`, `?? .serena/`). Target: `git diff 32eb918b8 47af314fa -- ENUMERATION.md` (204-line
patch), lab code `377b42f6f`, prod `55f918263`. Raw output (scratch, not durable):
`/tmp/claude-1000/s/706803645260/scratchpad/codex_prc267_r2.out`.

The reviewer agent re-opened the lines listed under EVIDENCE. Sub-items marked "Codex only" rest on Codex's reading
alone. Shape: ID | SEVERITY | UNIT | VERDICT | REASON | EVIDENCE | SCOPE (document fix only).

## Q1: F1-F9 applied?

| r1 | Applied | Note |
|---|---|---|
| F1 | partly | (a) applied; (b) misattributes the dataset read (R2-1, an error in r1 F1b itself); (c) applied for answer, but query/probe share the `KbRow` refusal (R2-1); (d) still SUSPECTED |
| F2 | yes, one overbroad sentence | R2-2 |
| F3 | yes, mode column still short of `--syncer` | R2-3 |
| F4 | yes, two lock descriptions overstate | R2-4 |
| F5 | yes, DONE-gate scope imprecise | R2-5 |
| F6 | yes, export and import phases conflated | R2-6 |
| F7 | yes | wording is now a cutover constraint |
| F8 | yes | `fork_routes.go:543-575`, `migration.go:735-748` (Codex ✓) |
| F9 | yes | `query_advanced.go:21-23`, `fork_vision_settings.go:486`, `canonical_plan.py:193,249`, `plan.go:21,28` (all ✓ reviewer agent) |

The §11 line "All nine were applied" is stronger than the diff supports for F1.

## Findings

### R2-1. Medium (Codex: High; downgraded because each sub-item corrects a citation or extends an existing "fails" list, and no mode's fail/pass conclusion flips). §3 enrich/index rows, Consequence bullets, §10
- VERDICT: incomplete and partly misattributed. (a)-(c) VERIFIED; (d), (e) Codex only.
- REASON:
  - (a) The enrich row cites the dataset read `get_vision_generation` at prod `artifact_enrichment.py:1550`. That line
    is in `restitch_group_displays` (def `:1533`), whose only caller is `scripts/restitch_group_displays.py`; no lab
    canonical module names it. The live strict re-check is `task_handler.py:769` (inside the `:766-771` the row
    already cites for the stamp). Fix: replace `:1550` with `task_handler.py:768-771`.
  - (b) Index: `task_executor.py:1828` is the cancellation cleanup (`cleanup_partial_document_index(...,
    vision_generation=task_vision_generation(task))`), not an unconditional writer call. The conclusion (index fails)
    holds through `:1702,1798`.
  - (c) Query and probe also serve `KnowledgebaseService.get_by_ids` from `KbRow` (`install_kb_adapters`,
    `canonical_query.py:529-550`, docstring "shared with answer mode"), so `annotate_group_displays` refuses on
    `kb.vision_generation` in query/probe too when group members are returned. The Consequence bullet "Answer fails
    on `KbRow`" and the §10 item "the `KB_FIELDS` field for answer" name answer only. This adds query/probe to a plan
    input.
  - (d) Codex only: answer also makes the bulk generation read on its vision paths (the row says "the same reads"),
    which the Consequence bullet for answer omits.
  - (e) Codex only: the probe's pure frames (`canonical_probe.py:188-214`) and enrich dry-run
    (`canonical_enrich.py:939-953`) bypass these reads, which would settle the doc's SUSPECTED F1d line. Not re-read.
- EVIDENCE: prod `artifact_enrichment.py:1533,1550`; prod `git grep restitch_group_displays` (script only); prod
  `task_handler.py:766-771`; prod `task_executor.py:1820-1829`; prod `search.py:1312-1319`; lab
  `canonical_query.py:439-449,529-550`.
- SCOPE: §3 enrich and index cells, Consequence bullets, the F1d SUSPECTED line, §10 "answer per mode" list.

### R2-2. Low (Codex: Medium; downgraded because the gN-refusal conclusion and the §10 two-carrier input stand). §3 query row
- VERDICT: builder attribution overbroad. VERIFIED.
- REASON: "`FrameKBs` ... returns alongside the frame and which the query and chat paths register" reads as if both
  paths use `FrameKBs`. Only chat does (`chat_fork.go:166`, the sole non-test caller). Query/probe `Shell.retrieve`
  builds `datasets` and `kbs` itself (`route.go:690-722`, `frameKB` per row). Also "admits only the gen-0 name": the
  registry also admits the legacy tenant name `ragflow_{t}_vision` (`registry.go:243`); "only the gen-0 per-dataset
  name" is exact.
- EVIDENCE: `route/datasets.go:39-50`; `route/route.go:690-722`; `chat_fork.go:166`; `registry.go:240-249`.
- SCOPE: the §3 query cell.

### R2-3. Medium. §4 G-table mode column
- VERDICT: G3 and G4 omit `--syncer`. VERIFIED by code path (not run).
- REASON: the syncer builds `NewSyncPruneService(documentService, nil)` (`syncer/syncer.go:60-61`); prune calls
  `DeleteStale` -> `DocumentService.DeleteDocument` -> `deleteDocumentFull`, which runs `GuardForkDocuments` and
  `forkGuard.Purge()` (`document_crud.go:217-218,292-297`) -> `PurgeDocument` -> `BumpPurgeTokenUnderFence`
  (`purge.go:115`) -> `BumpPurgeToken` (G4) -> `upsertMarkers` (G3). The guard is live in the syncer:
  `GuardForkDocuments` needs only `dao.DB`, a fork profile and `Purgers()` (`engine.Get()` and storage,
  `purge.go:337-384`), and `cmd/ragflow_server.go:716,729` initialise the doc engine and storage for every mode except
  the fork-abstain and repair early returns. No admission check sits on this path. G4's `--api` reach also includes
  document delete, not only DeleteDatasets. Codex only: the changed-source auto-reparse path refuses before its purge
  (`server/syncer/server.go:38-41` comment states it). G7, the re-arm row and the added `--admin`/`--ingestor` reach
  check out; prod stamps VG build work through `queue_raptor_o_graphrag_tasks` (`document_service.py:2124-2126`,
  stamp `:2511-2514`), so G5 "stamped work" holds.
- EVIDENCE: `syncer/prune_runner.go:88`; `service/sync_prune_service.go:48-63`; `document_crud.go:217-218,292-297`;
  `purge.go:115,337-384`; `visual_graph_ledger.go:182-196`; `cmd/ragflow_server.go:716,729`.
- SCOPE: G3/G4 mode cells.

### R2-4. Low (Codex: Medium; downgraded because the tenant-lock exceptions the bullet exists to record all stand). §2 lock bullet, §9 candidate
- VERDICT: two descriptions overstate. First sub-item VERIFIED; second partly Codex only.
- REASON:
  - "the availability toggles and their rollback hold nothing": when the fork document PATCH also resets, the toggle
    can run under the reset's run lease (`fork_document_update.go:203-210` passes the leased context to
    `updateDocumentStatusOnly`). On the other cited sites it holds nothing. None holds the tenant index lock, which is
    the point of the bullet. Fix: "hold no tenant lock (at most the reset's run lease)".
  - §9 "The index, enrichment and visual-graph writers ... hold the tenant lock": VG holds it
    (`forkrun/visualgraph.go:188`). Codex only: VG does not mutate the vision collection; its gateway refuses vision
    mutations (`forkindex/gateway.go:905-910`, not re-read). If so, "writers of that collection" are index,
    enrichment and the settings route.
  - Codex only: document purge's VG fence is released before the vision-point delete (`purge.go:114-135`). Consistent
    with the doc's "run lease only".
- EVIDENCE: `fork_document_update.go:198-211`; `document_parse.go:1011-1022`; `forkrun/visualgraph.go:188`;
  `sidecar.go:391`; `fork_vision_settings.go:78,268`.
- SCOPE: the two sentences.

### R2-5. Low (Codex: Medium; downgraded because the gate's existence, location and "no Go counterpart" are right). §7 DONE-gate bullet, §10
- VERDICT: gate scope imprecise. First two sub-items VERIFIED; third Codex only.
- REASON:
  - Prod compares only the stamps of document-ingestion tasks (`is_document_ingestion_task`) with the dataset's
    generation, under the locked gate rows, and returns "stale" (`document_service.py:2000-2031`). The doc says "each
    task's stamp".
  - `ingestion_service.go:981-988` is the call site of `completeTask` (def `:1014`), not its body.
  - Codex only: the §10 comparison must sit at the atomic settlement point, because Go projects task COMPLETED as
    document DONE (`ingestion_task.go:64-74`, `fork_document_update.go:50-62`, not re-read).
- EVIDENCE: prod `document_service.py:2000-2031`; lab `ingestion_service.go:981,1014`.
- SCOPE: §7 DONE-gate bullet and §10 item.

### R2-6. Medium (Codex: Medium). §2 lab-data row, §10
- VERDICT: export and import failures conflated; one claim too strong. VERIFIED except where marked.
- REASON:
  - "An export from a prod table that has `vision_generation` therefore fails": the column map runs at import
    (`mapKnowledgebase` has one caller, `importer.go:644`). Import fails. Codex only: export copies the `SELECT *` rows
    to JSON without the map.
  - "a gN dataset cannot be exported": export fails only if the gen-0 collection is absent (`export.go:859-865`).
    Prod keeps older generations until the operator sweep (`scripts/sweep_vision_generations.py:18-29`), so a bumped
    dataset can export the stale gen-0 collection silently. This turns a loud failure into silent wrong data, a plan
    input.
  - "prod's ALTER of 2026-11-30 says it does": supported (prod `vision_rag_phase1_audit.md:31957-31962`, `--apply`
    exit 0, `SHOW CREATE` on both tables).
- EVIDENCE: `labdata/statements.go:29,32`; `columns.go:208`; `importer.go:644`; `selection.go:26-28`;
  `export.go:859-865`; prod `scripts/sweep_vision_generations.py:18-29`.
- SCOPE: the §2 lab-data row and the §10 lab-data item.

## Q2: new wrong claims introduced by r2

R2-1(a) (carried from r1 F1b), R2-2 (FrameKBs attribution), R2-4 (lease and VG wording), R2-5, R2-6 (export vs
import), and §11's "All nine were applied". Checked correct by the reviewer agent: `vision_rag.py:150-157` raises,
`KbRow` refuses, `MarkEnrichmentDue` whole-struct upsert and its conflict columns, `IndexLockKey` (callers
`sidecar.go:391`, `fork_vision_settings.go:78`), `crud.go:547-561` bump before the `:602` drop and the
`visualgraph.go:488-505` token refusal, `rearmRow` `:296-323`, `DropDatasetVision` legacy delete
`vision_lifecycle.go:195-200`, G6 "prod stamps a literal 0" (prod `api/db/joint_services/memory_message_service.py:394`;
the doc's bare `memory_message_service.py` path is ambiguous but the line is right). Codex only: the golden `ownership`
text and `dataset_api_service.py:577-606`.

## Remaining risk (round cap reached)

- Regression of this doc: R2-1 to R2-6, each a correction inside an existing section.
- Pre-existing (code, not the doc): lab gen-0 naming and no generation-aware boundary or DONE settlement; dataset and
  user delete drop vision collections outside the tenant index lock (the §9 register candidate); purge, toggles and
  the importer write vision data outside the tenant lock.
- Pre-existing verification gap: present-day prod MySQL/Qdrant state not probed (the 11-30 deploy record only).

## Impact checked

Codex: `codegraph callers` for QueryHybrid, runForkVisionSteps, DropDatasetVision, FrameKBs, MarkEnrichmentDue,
rearmRow, BumpPurgeToken, upsertMarkers, IndexLockKey, completeTask, PurgeDocument, SetVisionDocAvailability,
Importer, colReader.done (results in the raw output), plus pinned `git show` on both trees.
Reviewer agent: `codegraph callers PurgeDocument|BumpPurgeTokenUnderFence|MarkEnrichmentDue`; `git grep` for literals
(`IndexLockKey(`, `FrameKBs(`, `mapKnowledgebase(`, `func (.*) completeTask`, `restitch_group_displays`,
`vision_generation` in prod); line reads with `git show 377b42f6f:` / `git show 55f918263:` for every EVIDENCE line
not marked "Codex only".

## Tests touched

None (docs only).

## Verdict

REVISE (Codex REVISE; reviewer agent concurs). R2-1(c), R2-3 and R2-6 change inputs the plan reads (query/probe
join the `KbRow` input, `--syncer` joins the G3/G4 writers, the export failure becomes a silent stale export), which
is the r1 REVISE bar. All six are bounded text corrections with the fix named in each SCOPE. Under the two-round cap
the operator decides between a doc-only fix commit without a third review and recording R2-1 to R2-6 as binding on
the P-RC267 plan.
