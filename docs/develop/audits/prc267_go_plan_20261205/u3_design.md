# P-RC267 U3 design: run snapshot and stamps (2026-12-06, r2: sol r1 F1-F9 applied, `u3_sol_r1_findings.md`)

This design implements PLAN.md (r3c, operator-approved 2026-12-05) §2 D2/D3, §3 row U3 and §4 row U3. It was
written at `prc267/go` `57ad77b26` (U1 + U2). §2 lists its clarifications against PLAN; they are binding on U4
where they say so.

## 0. Impact (CodeGraph `impact`, 2026-12-06, plus grep for tag-gated and tool sites)

| Symbol | Affected | Notes |
|---|---|---|
| `forkTask` | 16 | `run`, `checkAdmission`, `canonicalRange`, `PrepareEnrich`; the tests (figure, extras, enrich, admission). U3 does not change it (C4) |
| `ArmBuild` | 18 | one production caller, `fork_visual_graph.go:397` `snapshot`; the dao, service and admin vg tests |
| `rearmRow` | 18 | `Create`, `queueSource`, `createEnrichmentRow`; the marker, sweep and enrichment tests |
| `settingsGenerationOf` | 21 | `Finish` (the requeue), `SweepRow` → `release` (the hold release), and three MySQL integration tests (`enrichment_{mysql,lockorder,outage}_integration_test.go`) |
| `EnrichmentVerdict` | 141 | Adding a field changes no reader. Decode keeps its rules (C3) |
| `forkrun.Output` | 61 | `run`, `Run`, `runForkDocument`, `forkPipelineResult` |
| `VisualGraphInput` | 90 | mostly `visualgraph_test.go` fixtures (`newVGEnv`) |
| `AbstainExportAttempt` | 7 | `forkeval/abstain/command.go:285`, `abstain_test.go`, `command_test.go` |
| `forkrun.Store` implementers | — | `SQLStore`; `fakeStore` (`runner_test.go:178`); `recordingStore` (`record_manual_test.go:87`, **`//go:build manual`**: only the all-tags compile sees it) |
| `forkindex.Attempt` builders | — | `forkrun/sidecar.go:512`, `enrich.go:303`, `visualgraph.go:195`, `abstain.go:55,71`; **`tools/golabforkindex/main.go:88`** decodes it from a JSON config with `DisallowUnknownFields` |

## 1. Sites (read at 57ad77b26)

**The rule for every U3 site:** a generation comes only from:

- one `ProfileSnapshot` or `Generations` statement (the reads below);
- an enrichment verdict;
- a carrier filled from one of those two.

**No U3 site reads `entity.Knowledgebase.VisionGeneration`.** Since U1, the `in.KB` and `kb` structs carry a live value
from a different statement than `settings_generation`. Pins P3, P5, P12, P13 and P14 set the KB struct to a decoy
gM; each has a mutant that takes the KB field instead. The single exception is abstain (below).

**Reads.** Each read returns `settings_generation` and `vision_generation` from one statement (D2 read rule).

| # | Site | Today | U3 |
|---|---|---|---|
| R1 | run start `Runner.Run` (`forkrun/runner.go:303`) | `Store.Profile` | `Store.ProfileSnapshot` |
| R2 | backfill `EnrichmentBackfill.Queue` (`forkrun/enrichment.go:901`) | `Store.Profile` | `Store.ProfileSnapshot` |
| R3 | `Runner.VisualGraphInput` (`forkrun/visualgraph.go:102`) | `Store.Profile` | `Store.ProfileSnapshot` |
| R4 | `EnrichmentRows.Finish` requeue (`forkrun/enrichment_run.go:206`) | `settingsGenerationOf(docID)` | `generationsOf(docID)` |
| R5 | hold release `release` (`forkrun/enrichment_hold.go:50`, reached from `SweepRow`) | `settingsGenerationOf(docID)` | `generationsOf(docID)` |

**Shapes.**

- **`Store.ProfileSnapshot(ctx, kbID) (*entity.ForkDatasetProfile, int32, error)`.**
  - `SQLStore` implements it with a new `ForkProfileDAO.GetWithVisionGeneration(ctx, db, kbID)`: one SELECT of
    `fork_dataset_profile.*, knowledgebase.vision_generation`, `INNER JOIN knowledgebase ON knowledgebase.id =
    fork_dataset_profile.kb_id`, `WHERE fork_dataset_profile.kb_id = ?`. It scans into a local struct that embeds the
    profile.
  - No row (no profile, or no knowledgebase row) gives `(nil, 0, nil)`, as `Get` does. The callers' existing "dataset
    has no fork profile" error then fires.
  - `fakeStore` and `recordingStore` implement it.
- **`generationsOf(ctx, docID) (settings int64, vision int32, err error)`** replaces `settingsGenerationOf`, which is
  deleted.
  - The document→`kb_id` pluck stays a separate statement: a document's `kb_id` never changes.
  - The pair comes from a new `ForkProfileDAO.Generations(ctx, db, kbID) (int64, int32, error)`: one SELECT of both
    columns over the same INNER JOIN.
  - **It keeps `ForkProfileDAO.SettingsGeneration`'s missing-profile behaviour** (`dao/fork_profile.go:85-96`): no
    row is the error `dataset %s has no fork profile`, pinned. A missing knowledgebase row gives the same error.
  - `ForkProfileDAO.SettingsGeneration` stays for the fences' `CurrentGeneration` (D1: no second fence).
- **`Store.Profile` is unchanged.** Its readers name no collection:
  - `PrepareEnrich` (`enrich.go:112`);
  - the admission store (`admit.go:69,235`);
  - `forkeval/abstain` (`command.go:28,160`).

**Carriers.**

- **`forkrun.Output.VisionGeneration *int32`.** `run` sets it from R1 on every `Output` it returns.
  - It is a pointer so that U9's "a fork run that returns no stamp → error" can tell absence from g0.
  - `createEnrichmentRow` (`service/fork_enrichment.go:32`) needs it non-nil. On nil it logs the existing "row was
    not created" warning and creates no row (pinned).
- **`EnrichmentVerdict.VisionGeneration int32 \`json:"vision_generation"\`.**
- **`VisualGraphInput.VisionGeneration int32`**, from R3.
- **`VisionGeneration int32`** on `IndexAttempt`, `EnrichAttempt`, `AbstainExportAttempt` and
  `forkindex.Attempt` (`json:"vision_generation"`). Every `forkindex.Attempt{…}` builder copies it; the visual-graph
  build builds its `forkindex.Attempt` directly from `VisualGraphInput` (`visualgraph.go:195`) (sol F6).
  - **The abstain A/B attempt** (`abstain.go:71`, `Abstain: true`, no `Enrichment`, no `Vision`) reaches no name site
    and carries 0.
  - **`tools/golabforkindex` configs** accept an optional `"vision_generation"`; absent means 0. The tool's README or
    usage text says so, if it lists the keys.

**Name sites.** Each stops passing 0 and converts with `int64(…)` for `qdrant.VisionName`:

| Site | Generation source |
|---|---|
| `forkrun/runner.go:1021` `visionAttempt` | R1, passed as a new parameter |
| `forkrun/enrich.go:202` | `v.VisionGeneration` (the verdict) |
| `forkindex/visiongateway.go:59` `initVision` | `a.VisionGeneration` |
| `forkindex/enrichment.go:170` `visionReadName` | `a.VisionGeneration`. This serves both enrich and the abstain export (`abstain.go:54-55`: an `Enrichment` dry run goes through `initEnrichment`) |
| `forkindex/visualgraph.go:187` | `a.VisionGeneration` |

**Abstain export: a sixth site that PLAN does not list (G1).**

- `forkeval/abstain` `exportDocument` (`command.go:285`) builds an `AbstainExportAttempt` whose dry-run enrichment
  gateway names the vision collection.
- It has no settings fence or run lease (`abstain.go:49-52`); the command takes `TryLockArtifact` (`command.go:167`),
  not the tenant lock. So the D2 pairing rule does not apply. Its one dataset read is `readKB` (sol F7).
- U3 fills `AbstainExportAttempt.VisionGeneration` from that read's `kb.VisionGeneration`. This is the one stated
  exception to the KB-field rule above, and it is pinned.
- The sidecar side of abstain is not in D3. sol F7 read the trial tree: the vendored export reads only the text index
  (`canonical_abstain.py:318-331`, `artifact_enrichment.py:136-204`; `vision_index_name` sits only at `:1546`, `:1767`,
  `:1884`, which export never reaches), so no sidecar slot is needed. **Binding on U4:** re-check this against the
  committed step-4 vendor; add a slot only if export then reaches a generation read.

**Untouched by U3.** These stay at 0, as PLAN assigns them:

- U5: `forkquery/registry.go:248`;
- U10: `labdata/selection.go:29`;
- U6: `qdrant/vision.go:232`, `VisionCollectionNames` and the `vision_lifecycle.go` callers,
  `fork_vision_settings.go:369`.

**Stamps (column `task.vision_generation`).**

| Row | Writer | Value |
|---|---|---|
| G1 ledger | `Runner.run`: the `entity.Task` literal at `runner.go:437-438`, written by `Store.CreateLedger` (`:440`) | R1 |
| G2 create | `EnrichmentRows.Create` (`enrichment.go:254`) | `v.VisionGeneration` |
| G2 re-arm | `rearmRow` update map (`enrichment.go:322-323`) | `v.VisionGeneration` |
| G2 requeue | `Finish` update map (`enrichment_run.go:227`), only when `t.Requeue` | R4, also written into the verdict |
| G2 release | the release's update map (`enrichment_hold.go:95-96`) | R5, also written into the verdict |
| G5 vg build | `dao.ArmBuild` (new parameter `visionGeneration int32`): the create (`visual_graph_ledger.go:313-314`) and the re-arm `writeBuild` set map (`:348`). Caller `fork_visual_graph.go:397` passes `in.VisionGeneration` | R3 |
| G6 memory | none: the column default writes 0, as prod does | 0 |

- The exhausted write (`:342`) and `EndBuild` do not touch the column.
- **G2 verdict sources:**
  - the parse run, from `*out.VisionGeneration` in `createEnrichmentRow` (verdict `fork_enrichment.go:33`, Create `:35`);
  - the backfill, from R2;
  - the requeue, from R4;
  - the release, from R5.

**Rules digest.** U3 changes enrich's name source, so it raises `enrichmentRulesVersion` (`enrich_failure.go:147`)
from 4 to 5. It adds a comment clause in the existing style and re-records the `TestEnrichmentRulesDigest` digest.

## 2. Clarifications against PLAN

- **C1: the plan-request half of the backfill pin moves to U4 (binding on U4).**
  - The plan request's `scope` and `REQUEST_FIELDS` are closed sets (PLAN §1). Sending the key before U4's sidecar
    slot exists fails every plan call, and an unserialized parameter would be dead code.
  - U3 pins the backfill's verdict and column. U4 adds the wire field for the run **and** the backfill, with the
    "sends gN in its plan request" pin for both.
- **C2: a separate `ProfileSnapshot`; `Profile` is not widened.**
  - PLAN says "add `vision_generation` to `SQLStore.Profile`". `Profile` also serves the admission and abstain
    interfaces, which need no generation.
  - The separate method changes none of those, and it is the D2 one-statement read.
  - **Correction (advisor):** it does not by itself stop enrich from reading a live generation, because `in.KB` carries
    one. The KB-field rule in §1 and its decoy pins do that.
- **C3: a verdict without the key decodes to 0.**
  - Rows written before the deploy carry no key. No bump exists before U7, which ships in the same deploy (D4), so
    such a row is at g0.
  - `DecodeEnrichmentVerdict` keeps its rules and gains a comment that says this.
  - **Binding on U10** (sol F9): C3 holds only while no `task` row with an enrichment verdict is imported. The importer
    writes `ingestion_task` only today (`labdata/importer.go:706-721`); if U10 ever imports `task` rows, it must write
    the verdict's `vision_generation` explicitly.
- **C4: the `forkTask` key `vision_generation` moves to U4 (binding on U4).**
  - PLAN's U3 row names it. But `forkTask` output is bound byte for byte by four cross-boundary goldens, all read by
    sidecar tests: `go_vision_index_request.json`, `go_toc_index_request.json`, `go_parse_request_image.json` and
    `go_parse_request_extras.json` (written under `FORKRUN_UPDATE_GOLDEN=1`).
  - PLAN already gives U4 the first two and the cross-boundary golden work.
  - So does the open-set check of every reader of the task dict. Only the index and enrich dicts are vouched for
    (PLAN §1). Of the parse reader (`canonical.py:140-185`) only the first part was read, and the admit reader was not
    read.
  - With no deploy between the units (D4), the key's absence in U3 has no runtime effect.
  - U4 decides whether the key goes on every `forkTask` output or only on the index and enrich dicts (what D3
    needs), and re-records the goldens once.
  - **U3 changes no golden.** U3 does change the request JSON in one place: the `vision_generation` key on
    `forkindex.Attempt`, which is Go-internal except for the tool config.
- **G1: abstain export (§1)** is a name site that PLAN does not list. Its Go side is in U3, and its sidecar re-check is
  binding on U4.
- **PLAN amendment (sol F4):** C1 and C4 move work between the U3 and U4 rows of the operator-approved r3c. They change
  no decision (D1-D7). The lead records them in PLAN §7 as a unit reassignment, with U4's obligations, so U3's exit
  check reads PLAN §7, not only the U3 row.

## 3. Failure states

- **R1 error:** the run fails before the plan call and the ledger. Nothing is stamped.
- **R1 or R2 or R3 with no row:** the existing "no fork profile" error.
- **R2 error:** a store error. The backfill creates nothing.
- **R3 error:** a `VisualGraphInput` error, so no arm happens.
- **R4 or R5 error, including no profile:** returned before any write, as `settingsGenerationOf`'s errors are today.
- **`Output.VisionGeneration` nil at `createEnrichmentRow`:** a warning, and no row.

## 4. Pins (one per cell, written first, each mutation-checked; the cell × mutant table is recorded)

| # | Cell | Tier |
|---|---|---|
| P1 | `GetWithVisionGeneration` returns the profile and the generation from one SELECT: a GORM `DryRun` probe shows one statement with the JOIN; SQLite values; the same on lab MySQL through `go-lab-mysql-it.sh`. No profile → nil; profile without a knowledgebase row → nil | unit + integration |
| P2 | `Generations`: both values, one statement (same probe); no profile → the `no fork profile` error | unit + integration |
| P3 | G1: every ledger row of a run at gN carries N; KB struct decoy at gM | unit |
| P4 | G2 from a parse run: verdict and column equal `*Output.VisionGeneration`; nil → no row and the warning | unit (service) |
| P5 | G2 from the backfill at gN: verdict and column N; KB decoy gM | unit |
| P6 | `rearmRow`: an old row at gM re-armed with a gN verdict ends with column and verdict N | unit |
| P7 | `Finish` requeue: verdict and column carry R4's vision value, with the settings value from the same read; non-requeue finishes leave the column alone | unit |
| P8 | hold release: as P7, from R5 | unit |
| P9 | G5: `ArmBuild` create and re-arm write the parameter; the exhausted write and `EndBuild` leave it | unit (dao) |
| P9b | G5 handoff (sol F1): a service pin through `newVGFixture` with the dataset at N≠0 and a KB decoy: the build row's column equals N after the create **and** after a re-arm, so `snapshot` passes `in.VisionGeneration`, not 0 or the KB field | unit (service) |
| P10 | G6 is 0 (an existing pin named, or a new one) | unit |
| P11 | an R1 read error: no plan call, no ledger row | unit |
| P12 | index at gN, N≠0 (sol F2): `visionAttempt` names gN, the gateway **accepts** the gN name and refuses both gM and g0 in `initVision` (so a hard-coded 0 and a field dropped in the `sidecar.go:512` copy both fail); KB decoy gM | unit |
| P13 | enrich: verdict gN, live snapshot and KB struct at gM. `visionCollection`, `initVision`'s expected name and `visionReadName` are all gN, with N≠0: gN accepted, gM and g0 refused (sol F2); `PrepareEnrich` makes no `ProfileSnapshot` call (a counting fake) | unit |
| P14 | vg at N≠0: the read set is `{gN name, legacy}` from `in.VisionGeneration`; gM and g0 are not in it; KB decoy gM | unit |
| P15 | abstain export: `visionReadName` uses `kb.VisionGeneration` from `readKB` | unit |
| P16 | a pre-U3 verdict blob (no key) decodes to 0 (C3) | unit |
| P17 | a real `Run` at N≠0 with a KB decoy at gM returns `*Output.VisionGeneration == N` (sol F1), on every `Output` `run` returns | unit |
| P18 | the rules digest at version 5 | existing pin |
| P19 | `forkindex.Attempt` JSON (sol F8): a `DisallowUnknownFields` decode of an object with `vision_generation` fills it; one without gives 0 | unit (forkindex) |

## 5. Done criteria

- Every cell is pinned and its mutant killed, with the table in the commit message or a scratch report.
- `bash build.sh --test ./internal/... ./tools/... ./cmd/...` (through `go-lab-test.sh`) shows no failure against the
  168-`ok` baseline.
- The MySQL integration run passes for P1, P2 and the three existing `enrichment_*_integration_test.go` that reach
  `generationsOf`.
- **Fixtures (sol F3):** the INNER JOIN makes a profile without a `knowledgebase` row read as "no fork profile". The
  requeue and release fixtures seed none today (`enrichment_test.go:320-338` `sweepDB`,
  `enrichment_mysql_integration_test.go:23-46`, and every other fixture that reaches R1-R5). They gain the
  `knowledgebase` row. One explicit pin keeps the absent-row case: R4 with a profile but no KB row returns the error.
- The all-tags compile check (`-tags cgo,static,integration,manual,e2e,linux -run XXX_none`) shows no new failure.
  The only known failure is RC-497's candidate, `ingestion/task/pipeline_e2e_test.go:75,99`.
- The build in `build-u2adm/bin-prc267` links with LLD 20, and every mode's help runs.
- U2's grep pin (no `_vision` literal outside the codec) passes.
- One commit on `prc267/go`. The trial vendor files are never staged.

## 6. Implementation and review record

- **Implementation:**
  - `cf11b6476`: the code and the P1-P19 pins. 46 mutants, all killed.
  - `d73d0b889`: the §3 pins for the R2, R3 and R5 read errors. 6 mutants, all killed.
  - Lead-verified checks:
    - unit baseline: 168 `ok`;
    - all-tags compile: only RC-497 fails;
    - MySQL integration runs: green;
    - build with LLD 20.1.8 and the help of every mode: run.
- **Diff review r1** (2026-12-06; a byte-identical brief to sol and Neon in the same turn). Both returned **SHIP WITH
  FIXES**, and neither asked for a production change.
  - **sol** (`u3_diff_sol_r1.md`): F2, the R4 pin strength, is a should-fix. F1, F3 and F4 are notes. Codex rated F1
    blocking; it is the pre-existing `ensureHolds` order.
  - **Neon** (`u3_diff_neon_r1.md`; 697 s, after two empty runs on MCP allow-list denials): F1 (the enrich handoff
    when no vision collection exists, and `initVision` on an enrichment attempt) and F2 (R2 with no row) are
    should-fix. F3 duplicates sol F2. F4 (a negative generation) is skipped, because U2 pins `VisionName`'s refusal.
  - Fixed in `582be5b0b`, tests only: 11 mutants, all killed, and the baseline still at 168 `ok`.
  - **Residual:** M1b is killed by the unreadable-verdict check rather than by the chunk_ids comparison itself.
  - **Recorded gap:** P10 (G6 memory) is a struct-level check that does not insert the row.
  - No second round: every r1 finding was a test-only change, verified by its mutant.
