# Code review r1: vendor manifest format 2, a fork commit per file (TIER regular)

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-verified in-model (probes + 4 own mutants).
Scope: `git -C /home/jo/rf/ragflow_go-inv234 diff a93bca1d5..ddf6ef7b4` (1ec4ce2d1, d026cf940, 05f7c25de, f67732800, ddf6ef7b4).
Design: vendor_per_file_commit_design.md v1.2 (§11 binding, §7 pins). Codex left the worktree untouched (git status: only untracked .codegraph/.serena).

## Impact checked
- codegraph CLI (worktree index) callers/callees/impact for every new or changed vendor_tool symbol. plan_update <- update <- main; check_format <- verify, provenance, load_manifest; verify <- lab_imports.py:11 (the start-up check in every sidecar process), q1e_prodbug.materialise_oracle (:617, :623), record_lab_changes, plan_update, audit_report.
- Manifest writers: audit (bootstrap), plan_update/update, record_lab_changes, materialise_oracle (W4), migrate_format2.py. All emit format 2 with `commit`, no `dirty` (commit 1 already did, checked in `git show 1ec4ce2d1:vision_sidecar/vendor_tool.py` :202/:323).
- Readers: Go decodes files{bytes,sha256} and source_head only (non-strict); literal grep finds no remaining `dirty` reader outside tests, no caller of the deleted `copy` action or `--allow-lab-change` (the rebase prompt mentions it only in history lines :77/:80).

## Checks run
- `vendor_tool.py verify`: 1,331 files verified. `provenance --source /home/jo/rf/ragflow_p1`: 1,331 checked, 13 lab changes, 1,329 @22bb643, 2 @20f1a44f6.
- Migration against the manifest at a93bca1d5: same file set; bytes/sha256 unchanged for every entry; lab_change unchanged except the RC-135 pair, which became plain entries at 20f1a44f6; no `dirty`.
- test_vendor: 51 tests OK (1 skip: pin 22's pytest collect, no pytest on the host). test_q1e3_prodbug.OracleTests: 5 OK. The O3 quote occurs exactly once in q1e_prodbug.py.
- Own mutants in a scratch copy, all killed: M1 drop "bound twice" (test_r6_follows_pythons_binding_rules); M2 set comparison instead of counts (test_the_residue_is_a_multiset); M3 drop the importer tests in tests_required (test_tests_required_...); M4 retire regardless of digest (test_a_lab_change_the_fork_left_alone_keeps_its_bytes).
- rc135_tests_required.txt equals tests_required(closure graph, pair) recomputed (58 files, identical). The 57-file record: 58 `collected N` lines incl. test_symbol_lexicon.py 68; 19 FAILED in 3 files (10/8/1), identical files in the control.
- RC-141 verified in the fork: 221fc94ea dataset_skill_generator.py:547-556 passes clustering_threshold/clustering_ratio; raptor.py:169-183 has neither and no **kwargs; 502921159's constructor still had both; task_handler.py:335 imports the generator.

## Findings
| # | Severity | File:Line | Issue | Fix (SCOPE: what the fix may touch) | Status |
|---|---|---|---|---|---|
| 1 | Medium | vendor_tool.py:532-548, key at :669 | The R6 residue key's `detail` embeds the importee's full parameter list. Any unrelated signature change of an importee that carries residue therefore re-keys it: the old key counts as "resolved", the new key as "introduced", and the update is refused. Probe: base `f(1, bad=2)` against `def f(x)`, then update b.py to `def f(x, extra=0)`: REFUSED. Real tree: the RC-141 key embeds raptor.py's 12-parameter list, so any per-file move of raptor.py that touches the constructor is blocked, with no override, until the fork fixes RC-141. This contradicts §4.1/R2-3. | Keep the parameter list in the message (example), not in the key. SCOPE: bind_call reason text vs the key detail, Closure.violate/closure_message, design §4 R6 message example, the CLOSURE_RESIDUE pin, a new pin-21b cell | VERIFIED |
| 2 | Medium | vendor_tool.py:622-623, :730 | A package `__init__` that binds a submodule explicitly (`from . import b`) disables R4 and R6 through it: `from rag import b; b.f(1, 2)` and `b.NOPE` give no violation and 0 checked calls. 8 vendored `__init__.py` files use `from . import`. | When the binding is ("import", pkg, sub) and pkg.sub is a vendored module, resolve to the submodule. SCOPE: Closure.chain/is_submodule_ref, a pin-11a cell, re-run of CLOSURE_RESIDUE | VERIFIED (probe) |
| 3 | Low | vendor_tool.py:480, :499 | scope_locals resolves function-local relative imports with package `[]`, so R4/R6 skip names bound by them (`def g(): from .b import f; f(1, 2)`: no violation; the absolute form is caught). Real tree: 3 sites, rag/nlp/__init__.py:430/1114/1211 (`from . import rag_tokenizer`). | Pass the module's package into scope_locals. SCOPE: scope_locals and its caller in _visit, a pin-9/11c cell | VERIFIED (probe) |
| 4 | Low | vendor_tool.py:706 (resolve) | Names a module gets through `from m import *` are never resolved for R6: `from rag.b import *; f(1, 2)` gives no violation, no unchecked entry, 0 checked calls. 2 vendored files use star imports. | Resolve through module.stars (callable_of already follows stars), or at least list the call as unchecked. SCOPE: Closure.resolve/_call, a pin-11c cell | VERIFIED (probe) |
| 5 | Medium | vendor_tool.py:888-893 | tests_required takes only direct importers, but R6 follows re-exports. With rag.a re-exporting rag.b.f and rag.c calling it, updating rag/b.py gives `[]`, while the closure checked rag.c's call. The design's "every importer R3/R4/R6 touched" is not met, so a required test can drop out of the §4.2 run. | Record the importers R6/R4 actually checked against a changed file and feed them into `touched`. SCOPE: tests_required, Closure.check_call/check_chain recording, pin 22, a re-check of the RC-135 list (done here: no re-export path reaches symbol_lexicon names, so the 58 are complete) | VERIFIED (probe) |
| 6 | Low | vendor_tool.py:371/:379 (Module.imports is a set) | R1 violations are counted once per file, so a second import of the same missing module is not "introduced". Broader cause: plan_update evaluates `present` only for keys with excess > 0, so a residue R1 module that later appears in the fork is never demanded, whatever the counts. Harmless today: dla_cli and jina_server are absent at 22bb643 and at fork HEAD 221fc94ea. | Count imports per occurrence and evaluate `present` for every after-key. SCOPE: Module.imports, the plan_update R1 branch, a pin-8 cell | VERIFIED (probe) |
| 7 | Low | test_vendor.py:809-819 | Pin 22's pytest collection asserts only the last result (rag/c.py). Earlier lists (test_b, test_a) are never collected, so the "each listed file collects" cell is only partly pinned. | Collect every list. SCOPE: test_vendor.py pin 22 only | VERIFIED |
| 8 | Low | production_bug_register.md (RC-135 lab line, ~:2771-2773) | "19 failures in 3 files and 1 collection error ... identical in the control run": the control run has 57 files and excludes test_sse_producer_liveness.py, so the collection error was never compared. | Say the control covers the 19 failures only, and name the collection error separately (test_sse_producer_liveness.py, `KeyError: 'hosts'`: api/apps/__init__.py:41 builds the ES pool at import), which falls under none of MySQL, doc store or Jina script. SCOPE: the register RC-135 lab line (and the same clause in the ledger, if present) | VERIFIED |

## Verified clean
- §11 item 1 (R6 binding rules, unchecked constructors and decorated defs): met for directly imported names (pins 11c-11e, mutant M1). Findings 2-4 are resolution gaps around it, not wrong binding.
- §11 item 2 (multiset, no line numbers or commit ids): met for name, attribute and call keys (pins 21a/21b, M2), apart from findings 1 and 6.
- §11 item 3 (tests_required + forktest.sh): runner correct, apart from findings 5 and 7. forktest.sh: exit 2 on usage, a missing file or no runtime; exit 4 on a collection error or 0 collected; pytest's status otherwise. The `-o addopts=` deviation applies to the collect-only listing; the real run keeps the fork's addopts, including --strict-markers, so there is no false green.
- §11 item 4: met (commit 1 writers checked, pin 1, the UpdateTests audit fixture).
- §11 item 5: met (pin 17b, incl. duplicated path and path not in the manifest).
- §11 item 6: met (pins 6a/6b, M4). The retire flag is demanded exactly when the digest at C differs from fork_sha256, and "nothing to retire" covers both the equal-digest case and the no-lab-change case.
- §11 item 7: the 58-file tests_required list is complete for RC-135 (checked for finding 5: none of the 8 top-level importers of symbol_lexicon names is re-exported elsewhere, so no test is missed). The record logic and forktest are correct and the record is honest (57/58 files collect, 19 failures identical at the base). "All passed" is not met; that acceptance call belongs to the operator.
- Provenance ancestry, per-entry backward/sideways refusal, `source_head` moving only under --all, offline verify, materialise_oracle keeping `commit`, the O3 quote, RC-140 and RC-141 register text.

## Verdict
SHIP WITH FIXES: findings 1, 2 and 5 before the first real per-file update relies on the closure (1 blocks residue-carrying files; 2 and 5 under-check and under-select tests). The rest are Low. Codex said DO NOT SHIP, mainly on §11-7 (an operator call) and on the coverage gaps. Finding 1 fails closed: a false refusal with no override, and no bad manifest can result from it. Findings 2-6 fail open, but toward the required §4.2 lab test run. None corrupts the manifest. So this review does not adopt that verdict.

## Round 2 (6daa86c62)

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-verified in-model (own probes, real-tree recompute, 5 own mutants).
Scope: `git -C /home/jo/rf/ragflow_go-inv234 diff ddf6ef7b4..6daa86c62` (fix diff only). Last round (cap 2). Codex left the worktree untouched (git status: only untracked .codegraph/.serena). Codex's own unittest run failed with 43 errors (`No usable temporary directory found`: its read-only sandbox has no writable /tmp); the suite was run in-model instead (below).

### Impact checked
- codegraph CLI (worktree index), callers: `Closure.submodule` <- callable_of :651, chain :759, _call :855; `Closure.star_source` <- resolve :736; `Closure.exported` <- star_names :621, star_source :629; `Closure.check_call` <- _call :856, check_chain :782; `bind_call` <- check_call :794; `scope_locals` <- _visit :802/:808/:812; `Closure.imports_of` and `tests_required` <- plan_update :1041; `closure_message` <- plan_update :1029; `plan_update` <- update :1047.
- Literal grep: `examples` (now a (call, reason) tuple) is read only by plan_update :1029; `Module.imports` (now a Counter) only by _check :703 and imports_of :874 (`set(...)`); no reader outside vendor_tool.py. Other importers of vendor_tool (lab_imports.py, harness/q1e_prodbug.py, q1e3_prodbug_mutation_check.py, test_q1e3_prodbug.py, rc128/mutate.py, migrate_format2.py) call none of the changed symbols.
- `commit_tree` keeps allowlisted blobs only, so the F6 residue-module demand ("add --path X") always names an allowlisted path.

### Checks run
- `python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py`: 53 tests OK (1 skip, pin 22's pytest collection; no pytest on the host).
- Real tree recomputed: 11 residue keys (12 sites; `rag.svr.jina_server` x2), 11,228 checked calls; the RC-141 key is now `keyword clustering_threshold is not a parameter`. `tests_required(graph, [rag/utils/symbol_lexicon.py, its test])` = 59 files, identical to `rc135_tests_required.txt`. `deepdoc/vision/dla_cli.py` and `rag/svr/jina_server.py` are absent from the fork at 22bb64331 and at HEAD 5ecabd038, so the F6 demand refuses nothing today.
- Own mutants in scratch copies, all killed: M5 `submodule()` back to "unbound only" (test_r4_r6_reach_a_submodule_its_package_binds); M6 `imports_of` without `uses` (test_tests_required_...); M7 `star_source` resolution dropped (test_r6_call_shapes_bind_in_both_directions); M8 F6 `max(excess, ...)` dropped (test_r1_a_module_present_in_the_fork_must_be_vendored); M9 message reason (with parameter list) used as the key (pin 21b and the real-tree CLOSURE_RESIDUE pin).

### Round-1 findings
| R1 # | Closes? | Evidence (original probe against 6daa86c62) |
|---|---|---|
| 1 | Yes | base `f(1, bad=2)` vs `def f(x)`, then `def f(x, extra=0)`: same key `keyword bad is not a parameter` before and after; the message keeps the parameter list. Pin 21b, M9. |
| 2 | Yes (new edge R2-3) | `from . import b` and `import rag.b as b` in rag/__init__: `b.f(1, 2)` gives the call violation, `b.NOPE` the attribute violation; `from .b import b` and a rebinding `b = 3` are not taken for the submodule. Pin 11a, M5. |
| 3 | Yes | `def g(): from .b import f; f(1, 2)` and the same in an `__init__.py`: violation; `Module.package` of `rag/nlp/__init__.py` is `rag.nlp`, matching the top-level resolution. |
| 4 | Yes for one star (new edges R2-1, R2-2) | `from rag.b import *; f(1, 2)`: violation; `__all__ = ['_f']` exports `_f`; without `__all__` `_f` is not resolved (correct). M7. |
| 5 | Partly (R2-4) | The r1 probe (one re-export hop) now lists test_c; two hops do not. |
| 6 | Yes | `import rag.gone` twice plus `from rag.gone import x`: 3 sites; a residue module present at the commit is demanded. M8. |
| 7 | Yes | Every list and every file of it is collected (against the final tree; the test files do not change between lists). Runs only in the lab image. |
| 8 | Yes | Register and ledger: the control covers the 19 failures of the 57 files, the collection error of test_sse_producer_liveness.py is named separately and was never compared. 4 of 59 files miss the bar, 3 of them with a control. |

### Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | Low | vendor_tool.py:627-630 | `star_source` takes the FIRST star import that exports the name; Python binds the LAST. | Iterate `reversed(module.stars)`. | VERIFIED (probe) |
| R2-2 | Low | vendor_tool.py:655-658 | `callable_of` follows a nested star via `defines()`, not via `exported()`, so it can pick a name the source's `__all__`/underscore rule does not export; the F4 entry point now reaches this pre-existing fallback. | Use `name in self.exported(source)` and the last star (as R2-1). | VERIFIED (probe) |
| R2-3 | Low | vendor_tool.py:637-646 | `submodule()` ignores a star import that binds the same name in the package before `from . import b`. | Treat the name as no submodule when `self.star_names(module)` contains it, or leave as a recorded gap. | VERIFIED (probe) |
| R2-4 | Low | vendor_tool.py:785-789 | `uses` records the entry module and the final definition, not the intermediate re-exporters `callable_of` passes through, so round-1 F5 stays open for two or more hops. | Have callable_of return (or collect) every module it traverses and add them all to `uses`; extend pin 22 by a two-hop cell. | VERIFIED (probe) |

R2-1. UNIT: star_source (F4 fix). VERDICT: FAIL. REASON: Python's later `from m import *` overwrites an earlier one; the tool resolves to the first exporter. EVIDENCE: rag/b.py `def f(x)`, rag/c.py `def f(x, y)`, rag/a.py `from rag.b import *` / `from rag.c import *` / `f(1, 2)`: violation `call rag/a.py rag/b.py f too many positional arguments (2 given)` although the call binds (false refusal, no override); `f(1)` raises TypeError in Python and is not flagged. Not reachable today: the only vendored star imports are deepdoc/vision/ocr.py and recognizer.py, and the real-tree residue is unchanged. SCOPE: star_source; a pin-11c cell with two stars.

R2-2. UNIT: callable_of star fallback (pre-existing code, newly reachable through F4). VERDICT: FAIL. REASON: `defines(source, name)` is true for a name the source binds but does not export. EVIDENCE: rag/b.py `__all__ = ['other']` plus `def f(x)`, rag/d.py `def f(x, y)`, rag/a.py stars b then d, rag/c.py `from rag.a import *; f(1, 2)`: violation against rag/a.py (resolved to b.f) where Python binds d.f. No violation at ddf6ef7b4 (the star-bound name was never resolved). SCOPE: callable_of :655-658; a pin-11c cell.

R2-3. UNIT: Closure.submodule (F2 fix). VERDICT: FAIL (edge). REASON: the "bound only by importing that submodule" test looks at explicit bindings only; when an earlier star import already set `b` on the package, Python's `from . import b` finds the attribute (`_handle_fromlist` imports the submodule only when the attribute is missing) and `b` stays the function, while the tool takes the module. EVIDENCE: rag/__init__.py `from .impl import *` / `from . import b`, rag/impl.py `def b(x)`, rag/b.py, rag/a.py `from rag import b; b.__call__(1)`: violation `attribute rag/a.py rag/b.py __call__`. No vendored `__init__.py` star-imports (the two star files are not packages), so no exposure. Fails closed. SCOPE: submodule(); may stay a recorded gap.

R2-4. UNIT: tests_required via uses (F5 fix). VERDICT: PARTIAL. REASON: `check_call` adds `(source.name, origin)`; the modules between them are not recorded. EVIDENCE: rag/end.py `def f`, rag/mid.py and rag/a.py re-export it, rag/c.py `from rag.a import f; f(1)`, test_c imports rag.c: `tests_required(graph, ['rag/mid.py']) == []` while R6 resolved c's call through mid. RC-135's 59 are unaffected (r1 checked no re-export path reaches symbol_lexicon names). Fails open toward the §4.2 test selection only, never the manifest. SCOPE: callable_of/check_call recording, pin 22.

### Verified clean
- New-defect questions: `exported` follows Python's star rule (literal `__all__` wins, underscore names included only through it; probes). Submodule detection: no false positive for `from .b import b`, a rebinding assignment or `import rag.b` (binds `rag`); R2-3 is the only one found. Residue-module demand: refuses an unrelated update only when a missing module appears in the fork at the commit, and then names an allowlisted path the operator can add; neither real-tree R1 module exists in the fork today. tests_required: 58 -> 59 on RC-135, no blow-up; `uses` only adds files a check actually resolved against.
- Key/message split: every bind_call reason key is free of the importee's parameter list except `missing required argument <name>`, which names the importee parameter the call fails to supply (a rename there is a real change). `examples.setdefault` keeps the first site's text; message only.
- Ledger/register RC-135 wording matches the records (rc135_forktest_r1_added_file*.txt: 11 passed both sides).

### Tests touched
test_vendor.py: CLOSURE_RESIDUE (key text, jina_server x2), pin 8 F6 cell, new pin 11a (F2), pin 11c F3/F4 cells, new pin 21b (F1), pin 22 (F5 re-export cell, every list collected). Mutants M5-M9 kill them.

### Verdict
SHIP WITH FIXES. Findings 1-4 and 6-8 of round 1 close; 5 closes for one re-export hop. R2-1/R2-2 (fix: `reversed(module.stars)` and `exported()` in the fallback) and R2-4 (record every traversed module) are small and local; they need no further review round. R2-3 may be recorded as a gap. Codex: SHIP WITH FIXES (rated R2-1, R2-2, R2-4 Medium; downgraded here because none is reachable in the real tree today and none can write a bad manifest).

Remaining risk: all four are regressions only in the sense that the F2/F4 fixes made previously unchecked shapes checkable (R2-1..R2-3: a false refusal with no override, or a missed call, on star or package shapes the vendored tree does not contain); R2-4 is the pre-existing round-1 F5 gap, narrowed to two or more hops. The F6 demand can block every per-file update once the fork adds deepdoc/vision/dla_cli.py or rag/svr/jina_server.py, until that file is vendored (by design, actionable).
