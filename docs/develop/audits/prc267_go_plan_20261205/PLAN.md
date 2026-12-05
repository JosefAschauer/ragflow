# P-RC267 Go plan 2026-12-05 (r1, before review)

Handover `handover_20261205z_lab_next.md`, "Next" item 1. This plan answers the open items of
`prc267_go_enum_20261205/ENUMERATION.md` §10 and the binding gaps of §11. It adds no code. R2 of
`revendor_enum_20261205/ENUMERATION.md` §3 starts only after this plan is approved.

The four traces in this directory were written this session (read-only, at lab `b91015db0`, whose `internal`, `cmd`
and `vision_sidecar` are identical to the enumeration pin `377b42f6f`, and at prod `55f918263`):

- `trace_e3_done_settle.md`;
- `trace_r2_claims.md`;
- `trace_lock_and_prod_bump.md`;
- `impact.md`.

The lead re-read every row marked ✓.

## 1. Hard facts (closing the §11 gaps)

- **E3 is closed. Go never writes a document DONE** (✓).
  - `entity.Document` has no `run` field.
  - The status shown is the newest `ingestion_task.status`. The SQL is `latestIngestionTaskJoin` at
    `dao/document.go:150-178`; `document.run` is read only as a fallback for rows that predate the column.
  - `ingestion_task` is unique per document (`entity/ingestion_task.go:22`).
  - A fork run ends COMPLETED at `completeTask` (`ingestion/service/ingestion_service.go:981,1014`, then
    `MarkCompleted`). It runs in no transaction and takes no lock.
  - **Consequence:** the DONE gate's site is `completeTask`/`MarkCompleted`. It is a design choice, settled in U9.
- **R2-1d is confirmed** (✓).
  - Answer mode's bulk read is `KnowledgebaseService.get_vision_generations` (prod `knowledgebase_service.py:495`): a
    strict SELECT of `knowledgebase.vision_generation`.
  - Through the narrowed ORM, a column the lab lacks is a `MaskedColumn` (`canonical_answer.py:117`). It raises
    `SideEffectDenied` when the column is touched, so the answer turn fails closed.
  - **Consequence:** the dataset value must be a real `knowledgebase` column. A carrier in `fork_dataset_profile`
    cannot answer this read.
  - `annotate_group_displays` reads the value through `KbRow` as well. So answer, query and probe also need the
    `KB_FIELDS` slot.
- **R2-1e is confirmed.** The probe's pure frames and enrich dry-run never reach a generation read. The probe's
  `retrieve` frame does reach one.
- **R2-4 is confirmed.** The visual graph build only reads the vision collection; every write goes to the text index.
  The register's writer list drops it. Its read set (`forkindex/visualgraph.go:187`) still needs the generation name.
- **The register's "every writer holds the tenant lock" note (§6) is false.** Per writer (`trace_lock_and_prod_bump.md`
  B1-B5):
  - **Dataset delete and user delete: UNSAFE, narrow.**
    - The drop runs before the row transaction (✓ `crud.go:602` before `:650`).
    - A document created after the delete read its document list can end DONE with its vision points gone. The
      delete then refuses with `ErrDatasetChanged`.
    - Prod drops after the row delete.
  - **Document purge: SAFE.** It holds the run lease and the purge token, and its point deletes commute with the
    route's steps.
  - **Toggles at `document_dataset_update.go:146,217` and `document_parse.go:1019`: UNSAFE.**
    - An enrichment group insert forces `available_int = 1` (✓ `forkindex/enrichment.go:216`).
    - A toggle that holds no lease and disables the document between the loader read and the insert therefore
      leaves the new group points available.
    - Against a re-index of the same document the verdict is UNKNOWN.
    - The toggle under the PATCH's reset lease is SAFE.
  - **Lab-data import: SAFE.** The target is absent and collections are written before the rows. Its rollback is
    UNKNOWN: a check-then-delete with no lock.
- **The lab has no bump today** (`trace_lock_and_prod_bump.md` C).
  - No Go code writes a vision generation, and every name builder returns the gen-0 name.
  - Go serves the dataset update route, so the vendored `write_locked_dataset` never runs in the lab.
- **Prod as built (55f918263; `trace_lock_and_prod_bump.md` A1, A2):**
  - **The bump.** `vision_generation` bumps only in `write_locked_dataset`, from `update_dataset`.
    - Trigger: a V7 input changed (the enable flag, the full model id, quantization, sparse mode or model, the
      effective stages) and the exact count of the current generation's points is 0.
    - It is a compare-and-set.
    - It is refused while a parse is active.
  - **With points:**
    - a model change is refused;
    - an S2 sparse change (old mode not `off`) is refused;
    - quantization is converged in place after the commit (RC-357: D1, C, D3).
  - **Removed:** the empty-collection drop and the sparse wipe. Prod drops collections only in dataset delete (after
    the row delete) and in the operator sweep.
  - The other deviations of the as-built code from the 11-29 plan are tabled in the trace (A2).
- **The task dicts and the closed sets** (`trace_r2_claims.md` EXTRA, ✓ `KB_FIELDS` at `canonical_query.py:39`):
  - **Open:** the index and enrich task dict. Today a `vision_generation` key is accepted and passed through.
  - **Closed, so an extra key is refused today:**
    - the vg request, its `scope` and `TASK_FIELDS`;
    - the plan request, its `scope` and `DOC_FIELDS`;
    - `KB_FIELDS` (query, probe and answer), with Go's `FrameKB` (`frame.go:95-107`).
  - **Denied reads, no slot:** `dataset_lookup` (vg) and `Knowledgebases(Closed)` (plan; only `get_by_id`).
- **Impact** (`impact.md`; CodeGraph at depth 2, grep for method values, Serena not run):
  - **Largest blast radii:**
    - `forkquery.Dataset` 72;
    - `qdrant.TextCollection` 43;
    - `route.FrameKB` 37;
    - `EnrichmentRows.Create` 36;
    - `MarkEnrichmentDue` 32;
    - `BumpPurgeToken` 31.
  - **Name builders:** the 11 name builders are independent copies; only `qdrant.VisionCollectionNames` is shared.
    14 qdrant functions use `HasSuffix(_, "_vision")`.
  - **Whole-struct writes:**
    - `Knowledgebase`: `KnowledgebaseDAO.Create` (from `CreateDataset` and `CreateForkDataset`) and the importer
      `:654`.
    - `Task`: the G1-G7 creators.
  - **Migration:** both entities are in `autoMigrateModels()` (`database.go:259,263`). The explicit-ALTER precedent
    is `migrateForkSettingsGeneration` (`migration.go:1464`), with `requireForkSettingsBackfill` (`:1438`)
    refusing a server start on an unmigrated database.
  - **Callbacks:** none found by grep.

## 2. Decisions (in order of the tightest constraint)

### D1. Go bumps, as prod does. The lab's empty-collection drop, stage-raise drop and sparse wipe are deleted

The alternative was a constant 0: Go sends a 0 stamp, keeps its drop and wipe, and the vendored generation code idles.
It loses for three reasons:

- The lab would keep a second mechanism for the same job (AGENTS.md: converge to one implementation).
- It would keep the drop-before-commit window that RC-267 exists to remove. A lease lapse (W4) cannot stop an
  in-flight drop, and Qdrant has no conditional delete.
- It would diverge from the fork's behaviour on S2.

So, in the route (U7):

- The bump replaces both drops: a V7 input changed and the current generation holds 0 points. The bump creates no
  collection; the next ingest creates it.
- With points:
  - a model change is refused, comparing the full id (RC-332);
  - an S2 sparse change (old mode not `off`) is refused: the lab wipe goes. **Behaviour change:** today the lab wipes
    and allows the change;
  - quantization converges after the commit (D6);
  - stages raised to 3 on a collection without the global vector is refused (RC-333: the check reads the
    collection's schema, not the `hasGlobal` shortcut on an empty `case`).

**The relation to `settings_generation`:**

- It bumps on every vision change, as today, and stays the run fence.
- A `vision_generation` bump is always one of those changes. U7 makes both bumps happen in one transaction.
- **Invariant (pinned):** a commit that changes `knowledgebase.vision_generation` also increments
  `fork_dataset_profile.settings_generation`.
- Consequence: a run that read generation N meets `ErrSettingsChanged` at its next fenced index call (under the
  tenant lock) before it can write into N after a bump. The existing fence covers the vision generation, and no
  second fence is added.

### D2. Carrier: shared columns `knowledgebase.vision_generation` and `task.vision_generation`, as in prod

- **The dataset value is forced** (R2-1d): answer mode's ORM reads the column. A profile-row carrier would also leave
  the lab-data import with nothing to map prod's column onto.
- **The task stamp:**
  - a column on the `task` rows Go creates (G1 ledger, G2 enrichment, G5 vg build), with the same name and DDL as
    prod;
  - G6 (memory) stores 0, as prod does;
  - the markers (G3, G4, G7) keep the default of 0 and are never read for it.
  - `rearmRow` re-stamps the requeued row with the current value (a single-column add to its update map), so a
    re-armed row never carries a pre-bump stamp.
- **Read rule:** a run reads `vision_generation` together with the profile's `settings_generation` in **one
  statement** (the profile read at `runner.go:300` gains a JOIN on `knowledgebase`). A read that straddles a bump
  could otherwise pair N with S+1 and get past the fence.
- **No index:** prod has none on these columns, so there is nothing to reconcile.
- **Ingestion task (Go only):** `ingestion_task` gets no stamp. The DONE gate (U9) reads the run's G1 ledger stamps.

### D3. Slot per mode

| Mode | Value source | Slot | Sidecar side |
|---|---|---|---|
| index | the run's snapshot read (D2) | `forkTask` key `vision_generation` (open set) | none: the vendored `task_vision_generation(task)` reads it |
| enrich | the attempt's snapshot read, under the same rule | task dict key `vision_generation`, plus a scope field for the live re-check | `canonical_enrich.py` adapts `KnowledgebaseService.get_vision_generation` to answer from the scope. This is a stated reduction: Go's fence under the tenant lock is the real re-check (D1), so the adapter returns the value Go read at attempt start |
| plan | the run's snapshot read, taken before the plan call | plan `REQUEST_FIELDS`/`scope` gains `vision_generation`; Go `visioncanonical/plan.go` sends it | `Knowledgebases(Closed)` gains `get_vision_state`, answered from the request. No return path is needed: Go stamps the ledger rows itself with the value it sent |
| vg | KB-run start (prod N14) | vg `scope` gains `vision_generation` | `canonical_vg.py` adapts `get_vision_generation` from the scope |
| query, probe, answer | the route's dataset read | `KB_FIELDS` and `FrameKB` gain `vision_generation`; `forkquery.Dataset` gains it too | no adapter for query and probe (they read the frame). Answer reads the real column (D2) and `KbRow` (frame) |

**One source for both query carriers:**

- `FrameKBs` (chat) and the query route's own slices take `FrameKB.VisionGeneration` and
  `forkquery.Dataset.VisionGeneration` from the same row read.
- The registry admits exactly the name built from that value.
- If a bump lands between registration and the worker read, the worker searches the old generation. A bump requires
  0 points, so that collection is empty: the result loses nothing that existed before the bump. Documented, pinned.

### D4. Cutover: P-RC267 Go lands on the R2 branch and in the R2 deploy, not before

- **The fact that decides it:** before R2, the vendored index code derives the gen-0 name itself. Go's gateway
  matches names exactly, so once a dataset is at N ≥ 1 every vision write would be refused. A Go bump cannot be live
  before the vendored step-4 code is.
- **Mixed versions** (the sidecar is bind-mounted live; the binary is deployed separately). The closed sets refuse
  the new keys:
  - a new Go binary against the old sidecar fails plan, vg and query;
  - the reverse fails on the missing keys.
  - So no mixed window is allowed. Deploy is one step: preflight, then stop the app containers, `--migrate`, swap
    the binary and the sidecar bytes, start (U12).
- **Branch:** one worktree `/home/jo/rf/ragflow_go-prc267` (then `codegraph init`). The R2 vendor pass (its own
  reviewed unit list in the re-vendor enumeration) lands first. The P-RC267 units follow on top. Each unit is its own
  commit and passes its own package tests.
- **What gates R2.** R2 depends on the *approval* of this plan, not on its code. Every unit below is on the R2
  deploy path, because without them the vendored step 4 fails every vision mode closed (enumeration §3). Nothing in
  P-RC267 is on the Phase 8 / R1 path.

### D5. Golden route: Go reads the vendored golden

- R2 vendors `test/unit_test/rag/utils/rc267_vision_collection_name_golden.json` (`split_held.txt:69`) into
  `vision_sidecar/vendor/test/...`, hashed in `manifest.json`.
- The Go test reads that path relative to the repo, as `forksettings/golden_test.go:22` reads its own golden. After
  R2 there is exactly one byte source and no lab copy to keep in sync.
- **Lost alternatives:**
  - a lab copy under `testdata/`: two sources, plus a sha pin and a removal step;
  - a targeted pre-R2 vendor: unnecessary, since the Go code lands on the R2 branch anyway.

### D6. RC-357 shape in Go: prod's D1, C and D3

- The quantization PATCH moves out of the locked pre-commit steps.
- The route commits the row (and the bump, if any). Then a converge loop runs: a strict state read, the stall rule,
  and a PATCH followed by another read, inside a bounded deadline of 10 s.
- It answers with prod's D3 texts and never rolls back a committed save.
- The strict reader is ported: both vectors, the collection-level fallback, `mismatch` is read and then written,
  and only an absent collection counts as absent.
- **Windows:** RC-376 W5, W6, W8 and W9 close by construction: no store write before the commit, no snapshot
  comparison against a store step. W4 (a lease lapse during a PATCH) leaves only a post-commit converge that a
  repeat fixes.
- **RC-377 is taken:** the error suffix "the vision store steps already ran …" goes with the pre-commit steps. Errors
  after the commit (`fork_routes.go:745-752`) answer with D3's committed-save text.
- **No Go sweep (D2a/E4) in this package.** The generations a bump leaves behind are empty when it happens (the bump
  requires 0 points). A late writer is excluded by the fence. Recorded as a gap, not taken.

### D7. Delete and DONE gate

- **Delete (closes RC-479's delete half, B1/B2).**
  - Dataset delete and user delete list the tenant's collections and drop every generation that `owns` the dataset
    (golden O rows).
  - This happens **after** the row transaction commits, as in prod. Before it, the legacy points are deleted by a
    `kb_id` filter, as today.
  - A drop error after the commit is logged and reported. The collection is then an orphan that the next delete of
    the same id would not see: recorded as a gap, the same as prod's (prod leaves it to the sweep).
- **DONE gate (U9).** `completeTask`, for a fork document only, runs `MarkCompleted` in a transaction:
  1. `SELECT … FOR SHARE` on the `knowledgebase` row by primary key;
  2. read the run's G1 ledger stamps;
  3. COMPLETED only if every stamp equals the current `vision_generation`;
  4. otherwise the task goes to FAILED with prod's text "the dataset's vision settings changed during this parse;
     re-parse", and the document's points are purged through the existing purge.

  D1's fence makes this nearly unreachable. It covers the W4 lease-lapse window, as prod's settle gate does.
  EXPLAIN-check the locking read on lab MySQL (`feedback_locking_read_design_checks`).

### D8. RC dispositions

| RC | Taken here | How |
|---|---|---|
| RC-266 | no, with R2 | vendored `search.py` (Go picks no stages) |
| RC-267 | yes | D1-D7 |
| RC-332 | yes | U7: full model id compare |
| RC-333 | yes | U7: schema read for the stage raise |
| RC-342 | no, with R2 | T1 strict read, vendored |
| RC-357 / RC-376 | yes | D6 (Go) + R2 (vendored D5) |
| RC-377 | yes | D6 |
| RC-479 | delete half yes (D7). The toggle race and the importer rollback are **not**: neither is caused or fixed by a generation | the toggle race is a new candidate (RC-480, lab Go, class C), registered in the register commit. The importer rollback stays UNKNOWN, listed under RC-479 |
| RC-71, RC-272 | fire only if `PlanDocumentPatch` or a `parser_config` writer changes. Neither is planned | recorded as not firing |

## 3. Units

Every unit runs in the worktree, on top of the R2 vendor commit, with its pins written first. Tests go only through
`bash build.sh --test ./pkg/...`, and the sidecar suites run in the lab image (CLAUDE.md commands).

| Unit | Job | Input → output | Failure state | Needs |
|---|---|---|---|---|
| U0 | R2 vendor pass (its own unit list; the re-vendor enumeration §3). `task_executor.py` keeps `merge_vision_indexes_parser_config` for `chunk_builder.py` | prod HEAD → vendored bytes, manifest | the vendor tool refuses: stop, nothing below starts | plan approval |
| U1 schema | `VisionGeneration int64 \`gorm:"column:vision_generation;not null;default:0"\`` on `entity.Knowledgebase` and `entity.Task`. An explicit `migrateVisionGeneration` (ADD, NULL→0 + MODIFY, SET DEFAULT, as prod's helpers) next to `migrateForkSettingsGeneration`, and a start-time `require…` that refuses an unmigrated DB | entities → columns | migrate error: exit ≠ 0. Server start refuses when the column is missing | U0 |
| U2 name codec | one Go package (`internal/engine/qdrant` naming file): `VisionName(t, kb, gen)`, `ParseVisionName`, `Owns`. All 11 builders (enumeration §2 / `impact.md`) call it; the copies are deleted. The golden test binds E, R, P, X and O rows from the vendored path (D5) | golden → functions | a refused encode returns an error; callers fail closed | U0 |
| U3 snapshot + stamps | the run-start read (D2 rule). Stamps on G1, G2 and G5; G6 is 0. `rearmRow` re-stamps. `forkTask` key. Pass the value to every name site of the run (runner `:1017`, enrich `:201`, the gateways `visiongateway.go:57`, `enrichment.go:170`, `visualgraph.go:187`) | rows → stamps, names | a read error fails the run before the ledger write; nothing is stamped with a guess | U1, U2 |
| U4 boundary | the D3 slots: Go request structs and goldens (`go_vision_index_request.json`, `go_toc_index_request.json`, the enrich, plan and probe frame goldens); sidecar `canonical_plan.py`, `canonical_vg.py`, `canonical_enrich.py`, `canonical_query.py` (`KB_FIELDS`); cross-boundary golden on both sides (`feedback_cross_boundary_golden`) | slots → accepted reads | a missing key is refused by name on both sides (no default) | U3 |
| U5 query | `forkquery.Dataset.VisionGeneration`, `FrameKB`, registry admission (`registry.go:243-247`) from one read (D3). The `labdata/selection.go:27` export name moves with U10 | dataset rows → names | read error: the query fails as a DB error does | U2, U4 |
| U6 lifecycle | purge, image ids, availability and point deletes (`vision_lifecycle.go:125,156,210`, `DropDatasetVision`) take the current generation plus legacy. The delete list-and-drop after the row transaction (D7) needs a new `ListCollections` on the qdrant client | dataset row → names | drop error after the commit: logged and reported (D7 gap). An absent current collection is skipped as today | U2 |
| U7 route bump | D1 in `fork_vision_settings.go`: delete the drop, the stage drop and the wipe; add the bump rule, S2, RC-332 and RC-333; compare-and-set `UPDATE knowledgebase SET vision_generation = vision_generation + 1 WHERE id = ? AND vision_generation = ?` inside `applyInTx`, with `settings_generation++` in the same transaction | request → row (+ bump) | count error, lock or compare-and-set failure: refuse, roll back, nothing saved | U1, U2 |
| U8 RC-357 | D6: post-commit converge, strict reader, D3 texts, RC-377 suffix | commit → converged mode | deadline or stall: the committed save stands; the D3 text names the unconverged state; a repeat converges | U7 |
| U9 DONE gate | D7 in `completeTask` | ledger stamps + row → COMPLETED or FAILED | lock error: retried by the existing `backoff` (3 tries), then a transient error as today | U1, U3 |
| U10 lab-data | export: the name from the row's `vision_generation`; import: `mapKnowledgebase` and the task map read the column; the manifest names carry the generation | rows → manifest | a column it neither reads nor drops fails as today | U1, U2 |
| U11 records | ledger checkpoint, register (RC-267/332/333/357/376/377/479 status, RC-480 new, the corrected writer list), the rebase prompt and this plan's review record | – | – | all |
| U12 deploy | preflight: 0 RUNNING ingestion tasks, 0 running `artifact_enrichment` task rows, a MySQL backup. Then stop the app, `--migrate`, swap the binary and the sidecar bytes, start; one retrieval smoke per test dataset; log scan | branch → lab live | any step fails: restore the old binary and the main checkout's sidecar bytes. The additive columns stay (the old code ignores them) | U0-U11, reviews |

**Order:** U0 → U1 → U2 → {U3 → U4 → U5}, U6, U7 → U8, U9, U10 → U11 → U12.

- U6, U7 and U10 need only U1 and U2, but they share no file with U3-U5. One implementer (`feedback_lead_implementer_
  pipelining`) works through them in this order. Parallel editing is not planned because U3, U5 and U6 meet in
  `forkrun`.

## 4. Pins (input shapes × paths; one pin per cell, written before the code; each mutation-checked)

| Unit | Cells |
|---|---|
| U1 | migrate on a DB without the column, with a NULL-able column, and with a wrong default. A start without the column refuses |
| U2 | every golden row against the codec, including R4 and R5 (empty `kb_id`). A builder that bypasses the codec is caught by a grep test over `"_vision"` literals outside the codec |
| U3 | the stamp equals the dataset value for G1, G2 and G5; G6 is 0; `rearmRow` re-stamps. A straddling read is impossible (one statement). A read error stops the run before the ledger |
| U4 | each slot: present → used; absent → refused by name (Go and sidecar). The cross-boundary golden is byte-equal on both sides |
| U5 | a multi-KB query with mixed generations (each dataset its own name); the registry refuses another generation; a bump between registration and the worker read leaves an empty result for that dataset, not an error |
| U6 | purge, toggle and image ids at gN; delete drops g0..gN of its own dataset only, after the commit; a refused row delete drops nothing |
| U7 | each V7 input on 0 points bumps (with `settings_generation` + 1, the invariant); with points: model refused (full id, RC-332), S2 refused, off→on allowed, stage raise without global refused (RC-333); compare-and-set lost → refused; an active run → refused |
| U8 | converge: equal → no PATCH; differing → PATCH then read; stall → UNCONVERGED text; deadline → committed text; strict reader rows (both vectors, collection level, mismatch) |
| U9 | equal stamps → COMPLETED; a bump between the last write and completion → FAILED with the text and the purge; a non-fork document is untouched; EXPLAIN shows primary-key equality |
| U10 | export of a gN dataset ships gN; import maps the column; a prod table with the column imports |

## 5. Not taken (recorded gaps)

- Go sweep of stale generations (D2a/E4); orphaned drops after a failed post-commit drop (D7).
- E1 (chunk edits do not touch vision points; Go has no chunk sync of vision points, so there is no generation work)
  and E2 (no Go storage GC of vision collections).
- RC-480 (toggle race) and RC-479's importer rollback (D8).
- R2-1e's probe `retrieve` frame is covered by U4/U5 (the frame read). Its pure frames need nothing.

## 6. Review

- **This plan:** one sol pass (gpt-6.2-sol, `TIER: regular`), with a narrow brief:
  - D1 (bump and the deletions), D2 (carrier and the one-statement read), D4 (cutover and deploy order);
  - unit order and failure states;
  - pins against cells.
  - Findings go to `sol_r1_findings.md`.
- **The diff:** agy Neon and sol in the same turn with a byte-identical brief (handover item 4). Then one astra pass
  on U7, U8 and U9 (state machine and cross-process).

## 7. Review record

(empty)
