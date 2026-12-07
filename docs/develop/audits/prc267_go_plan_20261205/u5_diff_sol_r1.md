# P-RC267 U5 diff review, sol r1 (2026-12-07)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.174.0, `-s read-only`)

- Scope: `git diff f809746d9 2e833f58b`, 16 files. All files were read at `2e833f58b` with `git show`.
- Tier: regular.
- The invoking Claude reviewer checked each Codex finding against the code.
  - The severity of U5-01 is that reviewer's, not Codex's.
- Codex left the tree unchanged. `git status --short` shows only `.codegraph/` and `.serena/`.

## Impact checked

**Tools**

- Codex ran the `codegraph` CLI (`callers`, `node`, `impact`) on `DBStore.knowledgebases`, `Dataset`, `FrameKBs`,
  `Registry.Register`, `Registry.build` and `Shell.retrieve`. These runs are in the Codex log, lines 792-802,
  4615 and 8764. The index reported no error.
- The verifier used `git grep` at `2e833f58b` for constructor literals.

**Findings**

| Symbol | Callers, writers and readers |
|---|---|
| `forkquery.Dataset` | Production constructors: `route/datasets.go:48` (`FrameKBs`) and `route/route.go:716` (`Shell.retrieve`). Both set `VisionGeneration` from the row. `labdata/export.go:365` uses `labdata.Dataset`, a different type. Readers: `Registry.build`, `checkScope` and `Recheck` (dataset id). |
| `forkquery.Delegation` | Production constructors: `route/route.go:723` and `service/chat_fork.go:185`. In both, `Datasets` is the slice built above unchanged (`route.go:716`; `chat_fork.go:166` from `FrameKBs`). |
| `Registry.build` / `Register` | `Register` is `build`'s only caller. Test callers `retrieval/adapter_test.go:217` and `service/chunk/retrieval_fork_served_test.go:50` delegate g0 in g0 worlds (record §2). |
| `DBStore.knowledgebases` | It is the only SELECT. It is reached through `KnowledgebasesByIDs` (callers `route.go:442`, `handler.go:132`, `chat_fork.go:85`) and `KnowledgebaseByID`. No other non-test `Store` or `forkKBReader` implementation exists. |
| `FrameKBs` | `chat_fork.go:166` is the only production caller. Its two outputs are the answer frame's kbs and the delegation's datasets. |
| `Shell.retrieve` | `serve` is the only caller. Both carriers come from the same `byID[id]` row (`route.go:703-722`). |
| `probe_frames.json` (re-recorded golden) | The code readers at `2e833f58b` are `internal/forkquery/route/probe_test.go` and `vision_sidecar/test_canonical_probe.py`. Both ran green per the record. The other hits are documentation only. |

No production `Dataset` or `Delegation` constructor lacks the generation.

## Findings

| # | Severity | File:Line (at 2e833f58b) | Issue | Fix | Status |
|---|---|---|---|---|---|
| U5-01 | Low (Codex: Medium) | `vision_sidecar/test_canonical_query.py:1837-1840`, `test_canonical_answer.py:2320-2323` | In P14, the by-id kinds on g3 are checked as a set. The neighbour fetch's payload-only read therefore also satisfies the check for `_fetch_page_frames`' read. | In P14, identify the page-frame read on g3 by its requested ids (the `vision::<doc>::<page>` hashes). | VERIFIED |
| U5-02 | Low | `internal/forkquery/vision_generation_test.go:16-18,25,33` | P5 sends only V1's first `points/query` body, which is S19 MaxSim with `prefetch`. Design §4 P5, the test's own comment and the record's shape table all say S19/S20. The recorded V1 S20 sparse body (no `prefetch`) is not sent. | Add the recorded S20 body as a fifth shape: `recorded(t, "V1", "_vision/points/query", 2)`, the first body without `prefetch`. Otherwise correct the three statements. | VERIFIED |

### U5-01

- **Verdict:** pin precision.
- **Reason:** Codex removed the page-frame POST to g3 from a synthetic log, and `assert_bump_window` still
  passed. The check cannot single out `_fetch_page_frames`' read.
- **Why the real-code mutant is unlikely:**
  - `_fetch_page_frames` (`vendor/api/db/services/vision_pipeline.py:5744-5745`) lists names through
    `_vision_collection_names` and reads through the same `get_points_payloads` as the neighbour fetch.
  - The neighbour fetch's g3 read shows that `get_points_payloads` reads a listed, present g3.
  - `before_legacy == [g3] * 5` shows that the page-frame site lists g3.
  - So the only uncovered mutant is a `_fetch_page_frames` that lists g3 and then drops it before the shared
    reader.
- **Design:** §8 "F8 rest" names the two by-id branches (`get_points_payloads`, `retrieve_vision_vectors`), and both
  are asserted.
- **Scope:** test-only. The fix may touch `test_canonical_answer.py` P14 or `assert_bump_window`.

### U5-02

- **Verdict:** the pin is narrower than what it and the record claim.
- **Reason:** admission is name-keyed in `build`. The query shape check is chosen by collection kind and by whether
  `prefetch` is present (`shapes.go:620-625`), not by generation. So a generation fault is caught by every shape P5
  sends, and no U5 regression hides here.
- **Evidence:** V1's vision `points/query` recordings are, in order: prefetch=True, True, False, False. That makes
  index 0 S19 and index 2 S20.
- **Scope:** test-only. The fix may touch `internal/forkquery/vision_generation_test.go` (`visionShapeRequests`)
  or the record's shape-table wording.

## Verified clean

**Q1. Production (S1-S5)**

- `store.go:103-123`: `kbScan.VisionGeneration` is in the one SELECT (`k.vision_generation`) and is copied
  into `Knowledgebase`.
- `datasets.go:48-49` and `route.go:716-717`:
  - the delegated `Dataset` and the frame row are built from the same row value;
  - no later read (spelling recheck, embedding) feeds either carrier;
  - frame and delegation cannot disagree on a dataset's generation.
- `registry.go:253`: the vision name for each (tenant, dataset) pair uses `ds.VisionGeneration`. A codec error
  still aborts `build`, and the legacy name is unchanged.
- The change is minimal: three production files plus the struct field and comment.

**Q2. Pins and mutants**

- **M5:** P3 (`route/vision_generation_test.go:154-188`) puts KBV3 (at 3) first in the request and checks that
  first. It checks each delegated dataset against a constant map (`:181`) and each frame row pairwise (`:184`).
  A generation taken from `serve`'s first row gives KBV 3, so P3 fails.
- **M11:** P16 (`:192-200`) passes `{KBV: 17}` to `assertFrame`, which `DeepEqual`s each kb row against
  `want.VisionGeneration = generations[kb.ID]` (`golden_test.go:841`). A 0 want against the frame's 17 fails.
- **M9b** (the `kb_vision_generations` adapter at `canonical_query.py:555` answers `{}`):
  - `search.py:294-300` then lists no per-KB name, only the legacy one.
  - P8w fails at `test_canonical_query.py:1806`, because no g17 or g3 search is made.
  - P9-P14 fail at `:1835`, because the name before each legacy `exists` is no longer g3.
- **R2-1 is not vacuous.** P8w requires a non-empty `answered` set per seeded collection, contained in that
  dataset's seeded ids (`:1807-1809`). The gateway records `answered` only on a 200 query (`q1_fake_gateway.py:595`).
  P8w also requires image ids that only the vision fixtures carry (`-pk.png`, `-g3.png`, `:1814-1815`).
- **F8 rest is not vacuous.**
  - Absent cells: every g3 request is an `exists` (`:1847`). The by-id branches are shown to run on the legacy
    collection (`:1837-1840`).
  - Empty cells: two or more queries on g3 answer `[]`, plus a scroll and both by-id kinds on g3.
- **The request log is fresh for each cell.** `FakeGateway.configure` resets `requests`
  (`q1_fake_gateway.py:470-480`), and `ask_in_world` configures before it builds the world.
- The other mutants were checked against their assertion lines, and their outcomes were taken from the record.
  They were not rerun.

**Q3. Existing tests are not weakened**

- `golden_test.go`: existing callers are unchanged. They pass `nil`, so the want stays 0, as the `DeepEqual` on
  `FrameKB` already required.
- `route_test.go`: it only keeps `db` and adds the `nil` argument.
- `chat_fork_test.go`: the datasets are now asserted at 17 and 3, plus a pairwise frame check. This is stricter.
- `store_mysql_integration_test.go`: the helper is swapped for `mysqltest.Open(t, "forkquery_it", "")`. That
  helper has the same skip rule. Without `FORKQUERY_TEST_MYSQL_DB` it does the same create/drop, plus `IF EXISTS`.
  `TestGoldensMySQL` and `TestDBStoreMySQLCollation` are unchanged.
- `probe_test.go` plus `probe_frames.json`: the shared frame now carries 17, and `SharedFrameTests` reads the
  re-recorded file.

**Lead rulings:** D1 is recorded at `u5_implementation.md` §6. D2 and G1 are recorded at §6 and §7.

## Tests touched

- Go:
  - `internal/forkquery/vision_generation_test.go` (new: P5-P7, M12)
  - `internal/forkquery/route/vision_generation_test.go` (P1-P3, P16)
  - `golden_test.go`, `route_test.go`, `probe_test.go`, `store_mysql_integration_test.go` (P1m)
  - `internal/service/chat_fork_test.go` (P4)
- Sidecar:
  - `test_canonical_query.py` (P8w, P9, P10)
  - `test_canonical_probe.py` (P8, P8w, P11, P12)
  - `test_canonical_answer.py` (P8w, P13, P14)
  - `testdata/probe_frames.json`
- No tests were rerun in this review. The rc/ok lines cited in the record are relied on.

## Verdict

SHIP WITH FIXES.

- No production defect was found.
- Both fixes are Low and test-only. They can be applied in place or recorded as binding gaps for the next step.
- U5-02 needs either the S20 body in P5 or corrected wording in three places.

Remaining risk:

- G1 (accepted): the real `async_chat` is not shown to pass the frame's datasets to retrieval.
- G2: `_hydrate_group_members`' naming is pinned only through the shared adapter.
- U5-01 and U5-02 are coverage gaps on U5's new behaviour.
- None of these is a regression. G3 and G4 are environmental and pre-existing.
