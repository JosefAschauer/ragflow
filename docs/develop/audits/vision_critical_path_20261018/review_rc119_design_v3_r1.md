# RC-119 design v3 (narrow) — review r1

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model by the claude reviewer agent.
Scope: `rc119_parent_child_design.md` at 91925be8a (worktree `/home/jo/rf/ragflow_go-rc119`). Read-only; tree unchanged
(`git status --short`: only the untracked `.codegraph/`, `.serena/`). Out-of-scope gaps recorded in v3 §1/§6 are not re-raised.

## Impact checked

- `codegraph impact DatasetParserConfigBlock` (CLI, worktree index): `planForkDatasetConfig` (`fork_routes.go:708`) ←
  `updateForkDatasetPass` (`fork_routes.go:502`, inside the `ForkProfileDAO.UpdateConfig` callback, so `stored` is the
  fork profile's `parser_config`); `goldenRunners:451` / `TestGoldenCases:201` (`golden_test.go`). `codegraph callers
  planForkDatasetConfig`: the one site at `:502`. No callback or method-value site (Codex ran callers/callees for
  `DatasetParserConfigBlock`, `planForkDatasetConfig`, `mergeInto`; `mergeInto` is untouched by v3).
- Go GET returns the profile verbatim as `fork_parser_config` (`fork_routes.go:185-188`), so an echo body copies the stored
  three keys byte-for-byte. Fork PUT validates with `exclude_unset=True` (`p1:api/apps/restful_apis/dataset_api.py:310`),
  so an echoed `parent_child` dumps exactly the keys sent (`ParentChildConfig`, `p1:api/utils/validation_utils.py:466-470`).
- Python fixtures reaching the block: the helper cases `gen_fork_settings_golden.py:1239-1269` (including the
  `kb_shapes() × UI defaults save` loop at `:1266-1269`), and `merged()` (`:1271-1274`) used by the vision-guard and
  `_apply_vision_store_changes` cases. Vendored unit tests: `vision_sidecar/vendor/test/unit_test/api/apps/services/test_settings_prodbug_fixes.py:274-296`.
  Golden assertions: `vision_sidecar/test_fork_settings_golden.py:185-191`.

## Findings

### F1 — golden change list incomplete (Medium, VERIFIED)
- UNIT: §3 "Golden cases whose output changes" and the U2 stop rule.
- VERDICT: FAIL.
- REASON: 13 more existing cases change: `production KB shape 01–12` and `14` `<- UI defaults save` (loop at
  `gen_fork_settings_golden.py:1266-1269`). The page-off body (`ec false, cd "\n"`, no pc) over a stored config whose pc is
  absent or `{}` outputs `parent_child: {}` today (checked in `testdata/fork_settings_golden.json`), and
  `{use_parent_child:false, children_delimiter:"\n"}` under the off-branch object. Runtime stays off. Codex re-ran all 725
  golden cases with the proposed block substituted in memory: 16 change (the three listed + these 13); shapes 13, 15–22
  (synthetic pc `{false,"s"}`) are unchanged, as are the vision-guard/store fixtures (their stored config already holds
  `{false,"\n"}`, or the body carries no chunking key).
- EVIDENCE: design `:77-84`; generator `:1266-1269`; golden outputs `({}, False, '')` for shapes 01–12, 14.
- SCOPE: §3 list and U2 stop rule only (add the 13 cases). No behaviour change.
- Regression/pre-existing: new defect in v3's plan; as written, U2 would reject a correct implementation.

### F2 — repair predicate is blind to rows with no `children_delimiter` (Low, VERIFIED logic)
- UNIT: §4 inventory SELECT and both UPDATE conditions.
- VERDICT: FAIL (narrow).
- REASON: C is not wrapped in `COALESCE`. With `$.children_delimiter` absent, `JSON_TYPE(NULL)` and `JSON_UNQUOTE(NULL)` are
  SQL NULL, so `P = C`, `C = E` and `NOT(...)` are NULL, and the row is excluded from the SELECT and from both UPDATEs. The
  count check still balances, so it hides the row instead of catching it. Example: `{pc:{use_parent_child:false}, ec:true}`
  (or `{pc:{true,…}, no cd}`) is inconsistent and never selected.
- EVIDENCE: design `:111-116`, `:124-125`, `:133-134`. The corpus has no pc-carrying shape without cd (shapes 13, 15–22
  have cd), so no known prod row is affected. Codex checked the three-valued evaluation in SQLite, not on the target MySQL.
- SCOPE: define C once as `COALESCE((JSON_TYPE(...)='STRING' AND JSON_UNQUOTE(...)<>''), 0)` in all three statements.
- Regression/pre-existing: new defect in v3's SQL; no live impact established.

### F3 — §5 prod code assumes a dict stored `parent_child` (Low, SUSPECTED)
- UNIT: §5 prod fix steps (and the U1 vendored patch, which uses the same code).
- VERDICT: FAIL (robustness).
- REASON: `stored_pc = stored.get("parent_child") or {}` followed by `stored_pc.get(...)` raises `AttributeError` (HTTP 500)
  if a stored row holds a truthy non-object `parent_child`. Today the block never reads the stored pc. The Go port would
  need its own choice (fall back or `ErrNotObject`), which the golden cannot pin unless a case covers it.
- EVIDENCE: design `:152-153`. No corpus shape has a non-object pc (pc is absent, `{}` or an object), hence SUSPECTED.
- SCOPE: guard with `isinstance(stored_pc, dict)` (else `{}`) in §5 and the Go port, plus one golden case. Alternatively
  record it as an accepted gap.
- Regression/pre-existing: new code path, with no known data that triggers it.

### F4 — route: the fork-side unit test file is not in the run list (Low, VERIFIED)
- UNIT: §3 route U1.
- VERDICT: gap.
- REASON: `test_settings_prodbug_fixes.py:274-296` drives `update_dataset` itself (F-SET-5 tests). Both existing tests still
  pass under v3 (the first carries no trigger; in the second, `ec false` differs from the stored `true`, so the off branch
  runs and the test sees `cd ""`, `ec false`). The file is still the natural home for a fork-side echo pin, and U1 runs only
  `test_canonical.py test_vendor.py`. The golden alone covers the echo, so this is not blocking.
- EVIDENCE: design `:86-89`; test file `:274-296`.
- SCOPE: add that file to U1's run list, in the lab image as the sidecar README prescribes. An echo pin there is optional.

## Verified clean

- Q1 echo guard and §2 table: every cell matches the Go block (`dataset.go:251-279`) and the fork block
  (`p1:dataset_api_service.py:725-744`) followed by the recursive merge (`parser_config.go:170-180`, `:278-285`;
  `p1:api_utils.py:704`, `dataset_api_service.py:424-430`). Codex simulated 41 variants, including both page-off D'
  values. An absent request key correctly sets no equality requirement. OFF0 × echo is an echo because the body carries
  no `ec`.
- Q2 `:1255`: today `pc {true,"\n\n"}, ec false, cd ""` (the golden JSON confirms it; today's output is itself the TCM
  shape). Proposed: an echo, so it stays untouched and on. The change is intended (design `:159`) and safe: no web client sends `ec:true`
  without `pc`, and page-on carries `pc`. Pre-existing asymmetry, not a regression: `{enable_children:true}` alone over a
  stored OFF is not an echo and still lands in the off branch.
- Q3 off object: the D order (request non-empty → stored non-empty → `"\n"`) gives the specified object after the merge.
  No new inconsistent shape: the object replaces only the pc keys `use_parent_child`/`children_delimiter`, while `cd ""` and `ec false`
  are written as today. `:1251` (`parent_child: null` over `stored`) has the same bytes. U3 note: the Go D fallback must be
  truthiness-based (non-empty), not the presence-based `get(pc,key,def)` that the on branch uses.
- Q4 SQL otherwise: the JSON_TYPE guards handle JSON `null` and non-strings. For non-NULL C the two UPDATEs partition the
  inventory (UPDATE 2 re-evaluates the predicate after UPDATE 1, so the rows UPDATE 1 fixed drop out). Every selected row
  really changes, so the affected-row sum equals the SELECT count. Operator precedence reads `(P=C) AND (C=E)`. The `'\n'`
  literal is covered by the planned dry-run.
- Q5 route: the manifest has no `lab_change` for `api/apps/services/dataset_api_service.py` yet, so "fork digest = the
  current manifest sha" is right (`vendor_tool.py:280-295`). The generator wraps the whole `if req.get("parser_config")`
  statement (`gen_fork_settings_golden.py:353-355`), and Codex confirmed in memory that the longer block extracts. The
  v3 §6 "not verified: cut tolerating the longer block" item can be closed.

## Remaining risk

- Lab validator acceptance of echoed `parent_child` objects is still unverified (v3 §6). It is pre-existing, and pin 1 at
  route level settles it.
- A client that echoes the upstream `parser_config` column instead of `fork_parser_config` (both in the Go GET,
  `fork_routes.go:185-188`) is not recognised as an echo. That client falls through to today's flatten, so this is
  pre-existing, not a regression. SUSPECTED that no such client exists.
- The TCM × SDK pc = stored ambiguity holds until §4 runs (v3 records it; intended).
- None of the items above is a runtime regression. F1 and F2 are new plan or SQL defects. F3 is a new, untriggered code
  path. F4 is a route gap.

## Verdict

OK WITH FIXES (F1 required before U2; F2 before §4 runs; F3 and F4 recommended).
