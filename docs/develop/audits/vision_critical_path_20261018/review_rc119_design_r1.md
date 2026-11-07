# RC-119 design review r1 (TIER regular)

Reviewer: codex gpt-6.1-sol (profile: default). Every finding below was re-checked against the code by the
invoking reviewer agent, which also added F2, the second half of F3 and F5. Review of
`rc119_parent_child_design.md` (commit 2a096e46e). Read-only: Codex left the tree clean (`git status`: only the
untracked tool dirs `.codegraph/` and `.serena/`).

## Impact checked

CodeGraph is initialized in the worktree.

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `DatasetParserConfigBlock` | `codegraph impact` | `planForkDatasetConfig` (fork_routes.go:708) → `updateForkDatasetPass` (:469); `goldenRunners`/`TestGoldenCases` |
| `GetParserConfig` (forksettings) | `codegraph callers` | `DatasetParserConfig` (create.go:18), `DatasetChunkMethodBlock` (dataset.go:391), `chunkMethodSteps` (document.go:573), golden runner, tests |
| `DatasetParserConfig` | `codegraph callers` | `CreateForkDataset` (fork_routes.go:236), **`backfillForkDataset` (internal/dao/migration.go:1488)**, tests |
| `mergeParserConfig`, `mergeInto` | `codegraph impact/node` | `DatasetParserConfigBlock`, golden runner; `deepMerge` |
| `UploadSnapshot` | `codegraph impact/node` | `SnapshotDocumentConfig`, `DatasetConfigForDocument`, tests |
| Readers of `enable_children` / `use_parent_child` | grep (literals) in Go, `vision_sidecar/vendor`, p1 | parse path: none read them (element_grouping.py:57 writes `enable_children`). Upstream component path: pipeline_params.go:212,413, helpers.go:404,442, ingestion_parser_config_migration.go:1003-1069. Web form shows `enable_children` (children-delimiter-form.tsx:75) |
| p1 `get_parser_config` callers | grep | knowledgebase_service.py:530 (create), dataset_api_service.py:778 and document_api_service.py:121 (method switch, `None` config) |

## Findings

**F1**
- UNIT: Q1, §2 row "OFF (create default) × round trip" and §4 pin 6
- VERDICT: FAIL
- SEVERITY: Medium
- REASON: the create-default row has no `enable_children` (p1 create dumps `exclude_unset`, dataset_api.py:153-157, and the method defaults have no such key). The rule always writes the triple, so the first round trip adds `enable_children:false` and the row is not byte-identical. Today's block adds it too. The runtime result does not change.
- EVIDENCE: design :88, :140, :205; parser_config.go:95-98; vendor api_utils.py:503-506. Codex probe: `{pc:{false,"\n"}, cd:""}` became `{pc:{false,"\n"}, cd:"", ec:false}`.
- SCOPE: the wording of the cell and of pin 6. The row is runtime-identical, gains `ec:false`, and is byte-identical from the second write on.

**F2**
- UNIT: Q1/Q5, §2 row "OFF × enable_children:true alone (golden case :1254)", §4 pin 3 and the golden-change list
- VERDICT: FAIL
- SEVERITY: Medium
- REASON: the cited case is wrong, and so are its stored shape and its expected output. More golden outputs change than the design names. `gen_fork_settings_golden.py:1255-1256` "enable_children true without parent_child" runs over `pc_on` (stored ON, delimiter `"\n\n"`). Under §3 its output is on `"\n\n"`, not `"\n"`. Today it writes off and leaves the TCM shape, `pc` `{true,"\n\n"}`. Two more cases change under §3:
  - :1249 "parent_child off over stored on": today `{}` merges to nothing and `pc` stays `{true,"\n\n"}`, so the TCM shape is created. Proposed: `{false,"\n"}`.
  - :1253-1254 page-off over ON: today `pc` stays `{true,"\n\n"}`. Proposed: `{false,"\n"}`, because D is the request's `"\n"`.

  The design names only ":1254" as changing.
- EVIDENCE: gen_fork_settings_golden.py:1236-1256; design :93, :135, :147. The sidecar asserts at test_fork_settings_golden.py:186-191 check only `(cd, ec)`, and those still pass.
- SCOPE: fix the §2 row to cite :1255 over ON. Either add a separate OFF cell or add an OFF golden case. Pin 3 expects the stored delimiter. Name all three changed golden cases in §4.

**F3**
- UNIT: Q3, §1 row `GetParserConfig` ("Request-only input, no stored echo: unchanged") and §7 "Create … do not run this block"
- VERDICT: FAIL
- SEVERITY: Medium (Codex: High). Downgraded because the backfill runs once behind a marker and create takes only the request. The cells are still missing.
- REASON: the create/defaulting path is out of the rule's reach, and the design has no cell for it. Four cases:
  - (a) Create with a GET-copied TCM body flattens to on `"\n"` (`pc.use_parent_child` wins, parser_config.go:150-151; p1 api_utils.py:552-553). That is the probe_r2 result, and it holds today and after the fix.
  - (b) Create with an ASTRO-shaped body (`ec:true, cd:"\n"`, no `pc`) merges the naive default `pc {false,"\n"}`, so `elif pc` gives `cd:""`. The stored result is off `{pc false, ec true, cd ""}`, a fifth inconsistent shape that the table does not list.
  - (c) Create with `enable_children:true` alone gives the same off shape. After the fix, update treats the same body as on, so create and update disagree.
  - (d) `backfillForkDataset` feeds the **stored** profile through `DatasetParserConfig` → `GetParserConfig` (migration.go:1487-1489). On a fresh database migrated from production rows it turns TCM rows on (`cd "\n"`) and ASTRO rows off. It runs once behind `forkSettingsBackfilled` (migration.go:1416-1430), but nothing yet orders it after the §5 repair.

  §3 applied to create would not help: there is no stored `pc`, so an echoed object always "differs" and decides. What stops GET→create cloning is §5, not §3.
- EVIDENCE: design :41, :221-222; create.go:17-18; fork_routes.go:236; parser_config.go:122-154; migration.go:1416-1489; p5/probe_r2/probe.md:6-7.
- SCOPE: add create and backfill rows (TCM body, ASTRO body, `ec:true` alone, stored TCM/ASTRO through the backfill), each with an explicit decision. Either leave the create path unchanged and record the divergence and the "repair before any backfill/cutover" ordering, or apply a create-time consistency rule, which brings `GetParserConfig`, its golden cases and p1 `get_parser_config` into scope.

**F4**
- UNIT: Q1, §3 echo heuristic
- VERDICT: FAIL (missing cell)
- SEVERITY: Low
- REASON: the "equal to stored = GET echo" test misreads a real request to switch on when the stored row is inconsistent. Over TCM, an SDK body `{parent_child:{use_parent_child:true, children_delimiter:"\n"}}` with no flat keys equals the stored `pc`, so the flat path decides. The stored `cd` is `""`, so the result is **off**. Today the result is on. An SDK `pc:{use_parent_child:true}` without a delimiter differs and still switches on.
- EVIDENCE: design :111-115 and pseudocode :200-204; the update validator dumps `exclude_unset` (p1 dataset_api.py:310).
- SCOPE: add the cell, and state that the §5 repair is needed for the rule to be correct, not only as cleanup. Alternatively, let the flat path decide only when the request carries at least one flat key.

**F5**
- UNIT: Q4, §5 inventory and SQL
- VERDICT: FAIL
- SEVERITY: Medium
- REASON: the SELECT is not complete. It searches only for `use_parent_child=true AND cd=""`. That misses the ASTRO class beyond `bacba…` and the create-made `{pc false, ec true, cd ""}` shape (F3b/c). The "25 consistent" figure is the register's count, not a query in the design. Three further problems:
  - Lab: the probe dataset `33695765…` was created from TCM's config (create flattened it to `cd "\n"`), then corrected by a PUT without `pc`. It is therefore TCM-shaped and missing from the lab repair, unless the cleanup deleted it (SUSPECTED, not queried).
  - The ASTRO UPDATE writes a literal `"\n"` into `pc.children_delimiter`, not the row's own `cd`.
  - The guard `JSON_EXTRACT(...) = true` compares a JSON boolean with SQL `1`. Whether MySQL matches it is SUSPECTED, not verified. If it does not match, the UPDATE silently does nothing.
- EVIDENCE: design :160-185; probe_r2/probe.md:3-7.
- SCOPE: use one inventory SELECT with the full consistency predicate (§2 :76: `truthy(pc.use_parent_child)`, `cd != ""`, `truthy(ec)` not all equal) in prod and in the lab. Take `pc.children_delimiter` from `cd` when it is non-empty. Use `CAST('true' AS JSON)`, or check the SELECT count against the UPDATE's affected-row count.

  Document configs are clean (Codex agrees). Runtime reads `cd` only, and p1 propagates only vision keys to documents (dataset_api_service.py:166-220). Lab TCM had no parse between the faulty PUT and the 17:25 restore (units5_7_tcm.md:8). Ask the operator to run one `fork_document_config` SELECT for documents of TCM with `cd "\n"` before closing.

**F6**
- UNIT: Q5, §4 units U1/U2
- VERDICT: FAIL
- SEVERITY: Medium
- REASON: the route leaves out the provenance test. `api/apps/services/dataset_api_service.py` has no `lab_change` yet (manifest.json). `test_vendor.py:38-41` asserts that the recorded lab changes are exactly `LAB_CHANGES` (:21), and go_lab_rebase_prompt.md:52 requires "`test_vendor.py` taught to accept exactly that". After U1, `test_vendor` fails. U1/U2 also do not name these checks:
  - `pyright --project vision_sidecar/pyrightconfig.lab.json`
  - `test_fork_settings_golden`
  - `test_vendor`

  README:180-187 runs these in the lab image. `vision_sidecar` is bind-mounted live, so the design must say where they run (a throwaway container on the worktree).
- EVIDENCE: vision_sidecar/test_vendor.py:21,38-46; vision_sidecar/README.md:144-145,180-187.
- SCOPE: U1 adds the `LAB_CHANGES` entry (fork digest, `["RC-119"]`) and runs test_vendor and pyright (lab project). U2 runs test_fork_settings_golden and names where it runs.

## Verified clean

- Q2 authority: on the fork parse path only `children_delimiter` decides child splitting:
  - readers are vendor naive.py:1265, element_grouping.py:47-57 (writes `enable_children`, does not read it), artifact_enrichment.py:108, and the p1 equivalents;
  - no reader exists in rag/, deepdoc, the task executor, GraphRAG or RAPTOR.

  The Go readers of `use_parent_child`/`enable_children` are on the upstream component path, which the design scopes out. The web form shows `enable_children`, which agrees with `cd` in all four stored shapes.
- Every §2 "today" runtime result matches both the Go block (dataset.go:251-279) and p1 dataset_api_service.py:732-744. The remaining "proposed" cells match §6. Codex ran 36 in-memory probes of the extracted p1 block and the §6 pseudocode. Exceptions: F1 and F2.
- Origin of the TCM shape (`{}` merged recursively): confirmed in parser_config.go:170-180 and p1 api_utils.py:704.
- §7 open gap (validator): the Go `dataset_update` kind is validated by the vendored `UpdateDatasetReq` through the canonical-validate worker (validate.go:51). An echoed `pc` with both keys set dumps unchanged under `exclude_unset`. This is SUSPECTED-closed: read from the structure, not run.

## Tests touched

None. This is a design review. Codex ran its probes in memory, and no repository test was run.

## Verdict

OK WITH FIXES. The rule and most of the table hold. F2, F3, F5 and F6 must be folded in before U1. F1 and F4 are wording changes and one added cell.
