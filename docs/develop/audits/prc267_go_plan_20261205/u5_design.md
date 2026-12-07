# P-RC267 U5 design: the query carriers (2026-12-07, r1)

This design implements PLAN.md (r3c, operator-approved 2026-12-05) §2 D3 (the "query, probe, answer" row and "One
source for both query carriers"), §3 row U5 and §4 row U5. It also carries U4's binding note O3
(`u4_implementation.md` §7). It was written at `prc267/go` `d4198698d` (U1-U4 rebased onto U0). U5 changes Go only.
The sidecar half of D3 (`KB_FIELDS`, `get_vision_generations`) landed in U4 and is pinned there (Q11-Q15).

## 0. Impact (CodeGraph `callers`, 2026-12-07, untruncated, plus grep for unqualified literals in `forkquery`)

| Symbol | Production callers | Test callers | Notes |
|---|---|---|---|
| `forkquery.Dataset` (`registry.go:34`) | `route.FrameKBs` (`datasets.go:48`), `Shell.retrieve` (`route.go:714`); `checkScope` (`route.go:968`) reads `.ID` only | `gateway_test.go:296-305` (`datasets`, `tenantsOf`), `:321-323` (`register`), `:1858-1896` (`TestRegisterValidates`); `chat_fork_test.go:948` (`TestForkTurnDelegation`) | `labdata.Dataset` (`labdata/selection.go:13`) is a different type (U10) |
| `forkquery.Registry.Register` / `build` | through the interfaces `route.Delegations` (`frame.go:62`) and `forkanswer.Delegations` (`laberror.go:168`); called by `retrieve` (`route.go:721`) and `forkTurn` (`chat_fork.go:185`) | `gateway_test.go:323, 1314, 1330, 1859-1896, 2005, 2173` | admission is an exact-name map (`e.collections[name]`), §1 S4 |
| `DBStore.knowledgebases` (`store.go:107`) | `KnowledgebasesByIDs` (`:135`), `KnowledgebaseByID` (`:142`) | route goldens (`seed`), `store_mysql_integration_test.go` | every fork query, probe and chat row comes from this one SELECT (§1 S1) |
| `route.KnowledgebasesByIDs` | `Shell.retrieve` (`route.go:442`), `handler.go:132` (the route predicate, reads `.Profile` only), `chat_fork.go:85` (`forkRoute`, through `forkKBReader`) | — | |
| `route.KnowledgebaseByID` | `retrieve` `:606` (embedding of `kbIDs[0]`), `:708` (spelling refusal), `fork_eval.go:27,41` (tenant and parser_config only) | — | none of these builds a frame or a delegation |
| `FrameKBs` | `forkTurn` (`chat_fork.go:166`) | `TestFrameKBsCarryEachRowsVisionGeneration`, `TestVisionGenerationWireGolden` | |
| `frameKB` | `FrameKBs`, `retrieve` (`route.go:715`) | — | already copies `VisionGeneration` (U4) |

**Exit check for the generation-0 literals (`codegraph callers VisionName`).** After U5 the non-test sites that still
pass a literal 0 are exactly the ones PLAN assigns to later units:

- U6: `qdrant/vision_lifecycle.go:14` (`VisionCollectionNames`) and `qdrant/vision.go:232` (`DropVisionCollection`);
- U10: `labdata/selection.go:29`.

Every other `VisionName` caller (`runner.go:1042`, `enrich.go:206`, `visualgraph.go:187`, `enrichment.go:170`,
`visiongateway.go:59`) passes a value since U3. `registry.go:248` is U5's.

## 1. Sites (read at `d4198698d`)

- **S1 `DBStore.knowledgebases`** (`route/store.go:93-133`). `kbScan` gains `VisionGeneration int32`. The SELECT
  gains `k.vision_generation`, and the copy into `Knowledgebase` sets it. The column is `NOT NULL DEFAULT 0` after
  U1's migration, so the scan field is not a pointer.
- **S2 `FrameKBs`** (`route/datasets.go:39-51`, chat). `forkquery.Dataset` gets `VisionGeneration:
  rows[i].VisionGeneration`, from the same `rows[i]` that `frameKB` copies.
- **S3 `Shell.retrieve`** (`route/route.go:690-720`, query and probe). The loop reads `row := byID[id]`. `byID` is
  built from the `KnowledgebasesByIDs` rows of `:442`. Both the `forkquery.Dataset` (`:714`) and `frameKB(row, …)`
  (`:715`) take that row. The `:606` read (`kb`, the embedding of `kbIDs[0]`) and the `:708` read (spelling refusal)
  never feed either carrier, and U5 does not make them.
- **S4 `Registry.build`** (`forkquery/registry.go:233-255`). `qdrant.VisionName(tenant, ds.ID, 0)` becomes
  `qdrant.VisionName(tenant, ds.ID, int64(ds.VisionGeneration))`. The loop stays tenant × dataset, as the vendored
  `_vision_collection_names` (`search.py:297-300`) is. Admission is an exact-name lookup in `e.collections`, so a
  delegation at gN admits `…_gN_vision` (for N = 0 the unsuffixed name, U2's codec) and no other generation's
  name, for every request shape that names a vision collection (S24 relation scroll and S25 by-id read included).
- **S5 `forkquery.Dataset`** gains `VisionGeneration int32`. The comment on `Delegation.Vision`
  (`registry.go:50-54`) names the per-dataset collection at the dataset's generation.
- **Not in U5:** `labdata/selection.go` (U10); `vision_lifecycle.go` and `vision.go:232` (U6). `handler.go:132` and
  `fork_eval.go` read no generation.

## 2. Clarifications against PLAN

- **C1, the bump window.** PLAN D3 says a bump after the route's read leaves the request on the old generation. In
  Go the frame and the delegation are built from one row slice (S2, S3), so they cannot disagree; the only window
  is between the route's read and the worker's searches. The worker never reads the generation live (U4's adapter
  answers from the frame). A bump needs 0 points (D1), so the old generation's collection is empty or absent. The
  §4 cells P9-P14 pin what the worker does in that window, in each mode, with the fake gateway answering as the
  real Go gateway does (C2).
- **C2, what the gateway answers.** The Go gateway forwards `GET /collections/<name>/exists` for an admitted name
  (`gateway.go:142-194`) to Qdrant, which answers `exists: false` for an absent collection. The vendored
  `QdrantConnection.search` (`qdrant_conn.py:1605`) keeps only the names whose strict check
  (`_collection_exists_strict`) answers true (`:1626`). Since RC-464 a *failed* check raises; a false answer drops
  the name. A missing name raises only when a lexical expression is present (`:1635-1637`), which the vision
  branch's `[multi_expr]` search (`search.py:651-663`) does not send; the cells pin that the vision branch raises
  nothing. `q1_fake_gateway.FakeGateway` answers `{"exists": coll in store}` (`:513-514`), the same shape. The cells therefore run through the real `QdrantConnection` against
  `FakeGateway`, not through a `Store` stub, so they take the production branch (exists false → skip).
- **C3, the O3 binding, corrected path.** U4's note names `internal/forkquery/testdata/probe_frames.json`. The file
  is `vision_sidecar/testdata/probe_frames.json` (`probe_test.go:22`); there is no such file under
  `internal/forkquery/testdata/`. "The route golden" is `TestRetrieveLegsJobFrame` (the only Go test that writes a
  frame's `kbs` into a shared file). `assertFrame` (`golden_test.go:771`) does not compare `kbs` rows.
- **C4, where N≠0 comes from.** The golden world (`q1_retrieval_goldens.json` `world.datasets`) carries no
  `vision_generation`, and `seed` (`golden_test.go:522-528`) creates the knowledgebase rows without it, so every
  route golden runs at 0. U4's O5 keeps the fake world at 0, and U5 keeps it so: no generator change and no
  regeneration of `q1_retrieval_goldens.json`. N≠0 comes from a test-local row update after `seed`
  (`UPDATE knowledgebase SET vision_generation = 17 WHERE id = KB1`) in the tests that need it. `probeT1` does this,
  so `probe_frames.json` is re-recorded with `"vision_generation": 17` on both frames. The sidecar's
  `SharedFrameTests` (`test_canonical_probe.py:155-169`) reads the file through `read_probe_request`, which admits
  any in-range int (U4 Q12), so it passes unchanged; it is re-run.
- **C5, the U4 pins U5 relies on and does not repeat.** Q11 (`frameKB` copies the value), Q12 names (the vendored
  core names each row's generation under a query binding and an answer binding), Q13 (`get_vision_generations`) and
  Q14 (`annotate_group_displays`). U5 adds the probe binding's naming (P8) and the end-to-end bump cells.

## 3. Failure states

- **S1 read error:** `KnowledgebasesByIDs` returns the error. The query route fails as any store error does
  (`route.go:443-445`), chat as `fork chat: %w` (`chat_fork.go:86-88`). Nothing is registered.
- **The column is missing** (an unmigrated database): the SELECT fails with the driver's unknown-column error, the
  same path. U1's start-time `require…` refuses to start the server first, so this is reachable only in a test.
- **S4 encode refused** (`VisionName` returns an error, e.g. a negative generation): `Register` returns the error;
  the route answers `FailDelegation` (`route.go:723-725`), chat its existing register error. Nothing is sent to a
  worker.
- **The bump window (C1):** no error. The request searches the old generation's empty or absent collection and the
  legacy collection.

## 4. Pins (one per cell, written first, each mutation-checked; the cell × mutant table is recorded)

N = 17, decoy M = 3, as in U4.

| # | Cell | Tier |
|---|---|---|
| P1 | `DBStore.KnowledgebasesByIDs` over `openTestDB` with two seeded datasets at 17 and 3 returns each row's value; `KnowledgebaseByID` the same. A GORM `DryRun` probe of the SELECT shows `k.vision_generation` in one statement | unit (SQLite) |
| P1m | P1 on MySQL through `mysqlTestDB` (`store_mysql_integration_test.go`) | integration |
| P2 | `FrameKBs`: rows at 17 and 3 give `Dataset.VisionGeneration` 17 and 3, each equal to its `FrameKB` row's value | unit |
| P3 | `retrieve` (query route) with two datasets of one tenant at 17 and 3: the registered delegation's datasets and the frame's `kbs` carry 17 and 3, pairwise equal, and the registry admits `…_KBa_g17_vision` and `…_KBb_g3_vision` (through `Admitted`, or a spy on `Register` plus the real registry). `kbIDs[0]` is the dataset at 3, so a generation taken from the `:606` row fails the cell | unit (route) |
| P4 | `forkTurn` (chat): `TestForkTurnDelegation`'s two rows at 17 and 3 → `d.Datasets` and `frame.KBs` carry them, pairwise | unit (service) |
| P5 | registry, one tenant: a delegation with datasets at 17 and 0 admits `…_KBa_g17_vision`, the unsuffixed `…_KBb_vision` and the legacy name; it refuses `…_KBa_vision` (g0), `…_KBa_g16_vision`, `…_KBa_g18_vision` and `…_KBb_g1_vision`, on the exists, search (S23), relation scroll (S24) and by-id read (S25) shapes | unit (forkquery) |
| P6 | registry, two tenants × two datasets at 17 and 3: all four cross-product names carry their dataset's generation | unit (forkquery) |
| P7 | registry: a negative generation → `Register` refuses (the codec's error), nothing registered | unit (forkquery) |
| P8 | probe binding naming: `Dealer._vision_collection_names` under the probe worker's binding with rows at 0 and 17 → `…_vision` and `…_g17_vision` (C5: query and answer are Q12) | sidecar |
| P9 | bump window, query, **absent**: frame row at 3; `FakeGateway` holds `…_g4_vision` with the dataset's points and the legacy collection with the dataset's points; `…_g3_vision` absent. The worker answers with the legacy hits, sends no request naming g4, and raises nothing | sidecar (fake gateway) |
| P10 | bump window, query, **empty**: as P9 with `…_g3_vision` present and empty | sidecar |
| P11 | P9 in probe mode | sidecar |
| P12 | P10 in probe mode | sidecar |
| P13 | P9 in answer mode | sidecar |
| P14 | P10 in answer mode | sidecar |
| P15 | O3: `TestRetrieveLegsJobFrame` with `KB1` at 17 (C4) writes `"vision_generation": 17` into both frames of `probe_frames.json`; `SharedFrameTests` passes on the re-recorded file | unit + sidecar |

**Mutants (at least):**

| Mutant | Cells that must fail |
|---|---|
| M1 the SELECT drops `k.vision_generation` | P1, P1m |
| M2 the `kbScan` → `Knowledgebase` copy drops the field | P1, P1m |
| M3 `FrameKBs` leaves `Dataset.VisionGeneration` 0 | P2, P4 |
| M4 `retrieve` leaves `Dataset.VisionGeneration` 0 | P3 |
| M5 `retrieve` takes the generation from the `:606` row (`kb.VisionGeneration`) for every dataset | P3 |
| M6 `build` passes 0 | P3, P5, P6 |
| M7 `build` uses the first dataset's generation for all datasets | P5, P6 |
| M8 `build` passes `ds.VisionGeneration + 1` | P5 |
| M9 sidecar: the `get_vision_generations` adapter answers frame value + 1 (a live read stand-in) | P9-P14 (g4 is requested, or the hits change) |
| M10 `probeT1` without the row update | P15 |

If a fake for answer mode cannot reach the vendored `_vision_collection_names` through `QdrantConnection` and
`FakeGateway`, the implementer stops and reports; P13/P14 are not replaced by a `Store` stub without a lead ruling.

## 5. Done criteria

- Every cell is pinned and its mutant killed, with the table in the implementation record.
- `bash build.sh --test ./internal/forkquery/... ./internal/service/...` (through `go-lab-test.sh`) is green; then
  the package-scoped run of `./internal/...` shows no failure against the tip's baseline.
- The integration tier for `./internal/forkquery/route/` (`TestGoldensMySQL` and P1m) passes on the lab MySQL image
  through `go-lab-mysql-it.sh`.
- The all-tags compile check shows no new failure; the only known one is RC-497 (`pipeline_e2e_test.go:75,99`).
- Sidecar: `test_canonical_query`, `test_canonical_probe` and `test_canonical_answer` in the lab image show no
  pass → fail against `rebase_u0/suite_tip.json`; the class-(c) ids of `u0x/classes.tsv` stay as classed (U7/U8).
  `vendor_tool.py verify` ok; pyright on the lab config shows no new error.
- The build in `build-u2adm/bin-prc267` links with LLD 20, and every mode's help runs.
- U2's grep pin (no `_vision` literal outside the codec) passes.
- The exit check of §0 holds (only the U6 and U10 literal-0 sites remain).
- Commits on `prc267/go` in the worktree, staged by explicit path.

## 6. Review

- **This design:** one sol pass (`TIER: regular`), findings to `u5_sol_r1_findings.md`.
- **The diff:** sol, findings to `u5_diff_sol_r1.md`. The astra pass of PLAN §6 is for U7, U8 and U9, not U5.
