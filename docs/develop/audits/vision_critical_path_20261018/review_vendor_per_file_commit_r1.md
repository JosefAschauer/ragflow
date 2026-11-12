# Review r1 — vendor per-file commit design v1 (b69c7d5a4)

Reviewer: codex gpt-6.1-sol (profile: default), merged with reviewer-side checks; every finding re-verified
against code (Step 4). Raw Codex output: `/tmp/ragflow-go-codex-review.out` (final report from line 5853).
Codex left the tree unchanged (`git status --short`: untracked dirs only, as before).
Scope: `docs/develop/audits/vision_critical_path_20261018/vendor_per_file_commit_design.md` at `b69c7d5a4`.
Round 1 of max 2.

## Impact checked

- `LoadFactoryCatalog` (CodeGraph CLI `callers`): 9 callers (startForkRetrieval, wireForkModels, abstain
  NewCommands, embedding/golden/replay/chatmodel tests). CodeGraph MISSES `newForkRunner`
  (`internal/ingestion/service/fork_document.go:80`) and `startForkAdmission` (`fork_admission.go:45`); the grep
  sweep found both, so the design's G1/G3 rows hold, but its sentence "CodeGraph explore ... returned every Go
  caller" is not true of the CLI index.
- Go decoders: `LoadFactoryCatalog` decodes only `files{bytes,sha256}` (no `DisallowUnknownFields`), G1/G2
  decode `source_head`; an added `commit` key and a removed `dirty` key are invisible to Go. Confirmed.
- `vendor_tool.verify` (CodeGraph `callers --file`): `lab_imports.activate`, `main`, `plan_update`,
  `record_lab_changes`, `update`, 4 test_vendor tests. `plan_update` → `update` only. `record_lab_changes` →
  test_vendor, `test_q1e3_prodbug.make_repo` (+ `rc128/mutate.py`, not indexed).
- Literal sweep (`manifest.json|source_head|lab_change|fork_sha256|vendor_tool`, *.py *.go *.sh *.yml *.json,
  vendor excluded). Not in §1: `harness/gen_embedding_check_golden.py:115-119` (reader of `files[..].sha256`),
  `test_fork_settings_golden.py:326-335` `revendored` and `harness/q1e3_prodbug_mutation_check.py:439-447`
  `record` (in-place writers of `sha256`/`bytes` on scratch copies; they keep other keys, so format 2 is
  compatible), `q1e3_prodbug_mutation_check.py:243-246` (mutant O3 quotes the oracle writer's exact text).
- Python provenance consumers of `source_head`: canonical_{bootstrap,admit,validate,answer}, goldens P5/P6,
  tests P7 — as listed. `fork_retrieval.go:229` also logs `fork_commit` (label only).
- `copy` users: only `vision_sidecar/README.md:37-52,273`; the other `"copy"` hits are unrelated dict keys/ops.
- Fork checks (read-only): `22bb643` is an ancestor of `20f1a44f6`; the two recorded `missing_local_imports`
  modules (`rag.svr.jina_server`, `deepdoc.vision.dla_cli`) are absent at both commits.

## Findings

### F1 — High
UNIT: U4 closure (§4, "over the whole tree, both directions")
VERDICT: DO NOT SHIP as written
REASON: R2 applied to the whole vendored tree refuses the current base tree; every update, including the
RC-135 pair, would be refused for unrelated pre-existing name gaps.
EVIDENCE: an R2 approximation over the vendored tree at `22bb643` (top-level bindings incl. if/try/with
bodies, star imports, submodules) finds 10 violations: `api/apps/canvas_app.py`, `restful_apis/agent_api.py`
`from agent.component import LLM` (bound by `globals()[name] = obj`, `agent/component/__init__.py:43`;
`__all__` non-literal `:48`); `rag/app/naive.py:640` and `rag/flow/parser/parser.py:584` function-local
`from api.db.joint_services.tenant_model_service import ensure_mistral_ocr_from_env` (never defined in the fork
at 22bb643, 20f1a44f6 or HEAD — a pre-existing fork defect, register candidate); `rag/graphrag/general/smoke.py`
(3) and `light/smoke.py` (1) importing `update_graph`/`with_resolution`/`with_community`;
`test/.../test_wiki_incremental.py` (2) `CONCEPT_MIN_CLAIMS/SOURCES`. Codex found the same independently.
SCOPE: §4 text + U4: refuse only violations the update introduces (scratch-tree violations minus pre-update-tree
violations), report the residue as a recorded gap list like `missing_local_imports`; treat a module that
writes `globals()[...]` or defines module-level `__getattr__` as a dynamic exporter (recorded, not refused).
Pin: `closure(real vendor)` == the recorded residue.

### F2 — High
UNIT: U4 closure (§4 scope statement, worked example)
VERDICT: SHIP WITH FIXES
REASON: same-name signature drift passes R1–R5; the motivating RC-134/136 update produces a tree that raises
`TypeError` at runtime while the closure reports `ok`.
EVIDENCE: `dialog_service.py@22bb643:2004-2010` calls `_prompt_image_ids(..., max_images=...)`;
`vision_pipeline.py@20f1a44f6:5775` has no `max_images` (base `:5663-5665` had it). `dialog_service@22bb643:3561-3563`
calls `_selected_prompt_image_ids(..., max_images=...)`; at `20f1a44f6:2575` the parameter is `max_units`.
An AST probe lists 11 names dialog_service imports from citation_attribution / generator / vision_pipeline
whose signatures differ between the two commits. R3 only checks the names still exist. The design's test-run
safeguard is "the acceptance of each RC names them" — not enforced by the tool.
SCOPE: §4 + U4: either add R6 (for each `from m import f` where `f` is a FunctionDef whose argument list differs
between the importer's view and the vendored importee: check every call `f(...)` in the importer against the
new parameter names/positional count; refuse on mismatch), or make "importer moves with importee when the
imported function's signature changed" a refusal. Name the dialog_service call sites in the worked example.

### F3 — High
UNIT: U1+U2 landing order (§6), U5, U7
VERDICT: SHIP WITH FIXES
REASON: the first landing commit (U1+U2+U8 pins) activates format-2 `verify` while the oracle writer still
emits format-1 entries, and §5 step 3 requires `provenance` (U5) which lands two commits later.
EVIDENCE: `harness/q1e_prodbug.py:581-582` rebuilds each lab-changed entry as `{bytes, dirty, sha256}` (no
`commit`), then `vendor_tool.verify` (`:613`) — with U1's shape check that refuses all 13 lab-changed entries,
so the q1e oracle harness breaks between commit 1 and the U7 commit. §5 step 3 "verify and provenance --source
must both pass" vs order "U1+U2+U8 … then U5+U6+U7".
SCOPE: §6 order: land U7's oracle-writer change (and the W6/P3 fixtures, mutant O3 of F8) with U1+U2; either
land U5 with them or drop `provenance` from the migration acceptance until U5 lands.

### F4 — Medium
UNIT: U4 R2 + pin 9
VERDICT: SHIP WITH FIXES
REASON: a name listed only in a literal `__all__` is not a binding: `from m import NEW` raises `ImportError`
when `m` only has `__all__ = ["NEW"]`; pin 9 ("NEW only in `__all__` → pass") pins the wrong acceptance.
EVIDENCE: design `:298`, `:399`; Python semantics (Codex probe; `__all__` only governs `import *`).
SCOPE: drop `__all__` from R2's binding set (use it only for star-import expansion); invert pin 9's `__all__` cell.

### F5 — Medium
UNIT: U4 R4 + pin 11
VERDICT: SHIP WITH FIXES
REASON: R4 covers `import a.b as m` and `from a import b` but not plain `import a.b.c` followed by
`a.b.c.X` attribute chains, which runtime code uses.
EVIDENCE: `vendor/common/settings.py:30-34` `import rag.utils.es_conn` …; `:433-457`
`rag.utils.es_conn.ESConnection()`, `infinity_conn.InfinityConnection()`, …
SCOPE: R4 text + one pin cell for the dotted chain (resolve the longest vendored module prefix of the
attribute chain, check the next attribute).

### F6 — Medium
UNIT: U4 R5 vs U1/U2 (§4, §5 step 3)
VERDICT: SHIP WITH FIXES
REASON: R5 says a non-literal `load_prompt` "lands in `dynamic_import_files` (already recorded)"; it is not
recorded today, so if R5 extends `dependencies()`, the stored `dependencies` block of the migrated manifest no
longer equals the computed one and `verify` fails at every sidecar process start (R1, `lab_imports.py:36-38`)
until the manifest is re-recorded and api/ingestor/admin recreated again.
EVIDENCE: `vendor/rag/app/resume.py:203` `load_prompt(f"{name}{suffix}")`; manifest `dynamic_import_files`
(37 entries) does not contain `rag/app/resume.py`; `dependencies()` (`vendor_tool.py:123`) records only
`import_module`/`__import__`.
SCOPE: §4/§5: say where the R5 record lives (closure output, not `dependencies`), or plan the manifest
re-record + recreate in the U4 commit and pin it.

### F7 — Medium
UNIT: U3 update / U5 provenance (invariant B)
VERDICT: SHIP WITH FIXES
REASON: invariant B checks only `source_head`-relative ancestry, so `--path p --commit C0` where `p` is at
`C1` and `C0` is an ancestor of `C1` (or a sibling branch commit) moves `p` backward/sideways without a
refusal, contradicting "files only move forward"; `--all` at such a `C0` does the same to every entry.
EVIDENCE: design `:182-183`, §3.1 step 2 (`:209-210`), pin 7 (`:397`) only tests against `source_head`.
SCOPE: §3.1 step 2: for every named entry (every entry under `--all`) require `merge-base --is-ancestor
entry.commit C`; add the pin cell (entry at `two`, update at `one` while `source_head == base`).

### F8 — Medium
UNIT: U2 migration (§5 steps 1–2, pin 17)
VERDICT: SHIP WITH FIXES
REASON: the spec is self-contradictory for the RC-135 entries: step 1 sets every `commit = source_head` with
precondition "plain sha256 == 22bb643 blob" and keeps `lab_change`; step 2 turns two `lab_change` entries into
plain entries at `20f1a44f6`; the script has no stated rule for which entries convert or to which commit, and
pin 17 has no cell for it.
EVIDENCE: design `:341-352`, `:407`; on `bbecac5b5` the two entries carry `lab_change.fork_sha256 == 22bb643
blob` and `sha256 == 20f1a44f6 blob` (design §0; Codex confirmed both digests).
SCOPE: the script takes an explicit `{path: commit}` conversion list; precondition per converted entry:
`sha256 == blob(commit:path)`, `fork_sha256 == blob(22bb643:path)`, commit descends from base; pin 17 gains
that cell and a refusal cell.

### F9 — Low
UNIT: U7 / §1
VERDICT: SHIP WITH FIXES
REASON: mutant O3 of the prescribed mutation check quotes the oracle writer's exact current text (with
`dirty`); U7 changes that text, so the mutation run cannot apply O3.
EVIDENCE: `harness/q1e3_prodbug_mutation_check.py:243-246` vs `harness/q1e_prodbug.py:581-582`.
SCOPE: §1 row for the mutation driver; U7 updates O3 with its target.

### F10 — Low
UNIT: §1 enumeration
VERDICT: SHIP WITH FIXES (doc)
REASON: three readers/writers missing (all format-2 compatible, so no code impact).
EVIDENCE: `gen_embedding_check_golden.py:115-119`; `test_fork_settings_golden.py:326-335`;
`q1e3_prodbug_mutation_check.py:439-447`.
SCOPE: §1 rows only.

### F11 — Low
UNIT: §7 pins
VERDICT: SHIP WITH FIXES
REASON: cells without a pin: real-tree closure residue (F1), signature drift (F2), `__all__` inverted (F4),
dotted chain (F5), R5 record placement (F6), backward move (F7), RC-135 conversion (F8), relative-import and
function-local-import closure cases, invariant B in `provenance` (§3.3 has it, pin 14 does not). Pin 3 must make
`rag/a.py` also differ at `two`, otherwise it does not prove the "Unlisted file differs" sweep is gone.
EVIDENCE: design `:388-410`.
SCOPE: §7 table.

## Verified clean

- Q1 Go side: G1–G7 and T1–T4 complete (grep + CodeGraph; CodeGraph alone misses 2).
- Q2 format: `source_head` as base + `manifest_sha256` as the mixture identity is sound; G7 compares both;
  kept-lab-change commit bump is consistent (fork digest unchanged ⇒ invariant `fork_sha256 == blob(commit)`
  holds); retire-only-by-update with `nothing to retire` is sound. All 1331 entries meet the base-digest
  precondition (Codex, re-checked digests for the RC-135 pair).
- Q3 relative imports: `dependencies()` resolves `level` correctly (`vendor_tool.py:120`); function-local
  imports are seen (`ast.walk`). No production `.md` loader other than `load_prompt`; `PROMPT_JINJA_ENV`
  renders strings already loaded by it; no `.jinja` files are vendored today. No `rag/res` change in the range.
- Q4 `copy`: no script, harness, Dockerfile or workflow uses it; only README `:37-52,273`. Deleting is safe
  with the README rewritten.

## Not covered by the closure (stated, not findings)

getattr/`globals()` dynamic access, JSON data-file schema (`rag/res/*.json`, symbol maps,
`conf/llm_factories.json`), pytest fixtures resolved by name from `conftest.py`, and behaviour at mixed
commits. These rest on the lab-image test run, which the design names but `update` does not enforce (F2).

## Verdict

SHIP WITH FIXES (design). F1 alone would stop U4 from accepting any update, and F3 breaks the oracle
harness between landing commits; both are scoping/order fixes, not a redesign. Codex's own verdict was DO NOT
SHIP on F1+F3; after verification both have bounded fixes in §4/§6, so this review records SHIP WITH FIXES with
F1–F3 binding before implementation.

Remaining risk: the closure proves existence only; signature (unless R6), fixture and data drift at mixed
commits are caught only by running the named tests in the lab image. That is a property of per-file vendoring
(new), not a regression of the current tool, which never mixes commits. Pre-existing fork defect found:
`ensure_mistral_ocr_from_env` is imported by `rag/app/naive.py:640` and `rag/flow/parser/parser.py:584` but
defined nowhere in the fork (22bb643, 20f1a44f6, HEAD) — goes to `production_bug_register.md`.

## Round 2 (v1.1, 55516bfe2)

Reviewer: codex gpt-6.1-sol (profile: default), merged with reviewer-side checks; every finding re-verified
against code (Step 4). Scope: `git diff b26c49715 55516bfe2 -- vendor_per_file_commit_design.md` only.
Raw Codex output: `/tmp/ragflow-go-codex-review.out` (final report from line 4825). Codex left the tree
unchanged (`git status --short`: untracked dirs only). Round 2 of max 2 (last).

### Impact checked

- CodeGraph CLI (`impact`/`callers`/`callees --file`, Codex): `verify` ← `lab_imports.activate`, `main`,
  `plan_update`, `update`, `record_lab_changes`, vendor/oracle tests; `plan_update` ← `update` only;
  `update` ← `main`, `UpdateTests`; `audit` ← `main`, `UpdateTests.setUp`; `record_lab_changes` ← fixtures +
  `rc128/mutate.py` (literal sweep); `materialise_oracle` ← `prod_harness_phase`. Proposed `closure`,
  `provenance`, `migrate_format2.py` do not exist yet. `LoadFactoryCatalog`: the current index now lists 9
  callers **including** `newForkRunner` and `startForkAdmission` (the design's "CodeGraph misses two" sentence
  is stale against today's index; the rule "CodeGraph plus the literal grep" stays correct, no finding).
- Cited lines re-read (reviewer): `vendor_tool.py:120` (level resolution), `:123` (`import_module`);
  `agent/component/__init__.py:43` (`globals()[name] = obj`), `:48` (non-literal `__all__`);
  `common/settings.py:30-34`, `:433-436`; `rag/app/resume.py:203`; W7 `q1e3_prodbug_mutation_check.py:439-447`;
  W8 `test_fork_settings_golden.py:326-335`; W9 `:243-246` vs `q1e_prodbug.py:581-582`; P10
  `gen_embedding_check_golden.py:115-119`; P11 `fork_retrieval.go:229`; `fork_document.go:80`,
  `fork_admission.go:45`; register `:2781` (RC-140). Fork (read-only `git show`): `dialog_service@22bb643:2004-2010`
  and `:3561-3563` call with `max_images=`; `vision_pipeline@20f1a44f6:5775-5783` `_prompt_image_ids` has no
  `max_images`; `:2575` names it `max_units`. All match. Codex adds a third `_selected_prompt_image_ids(...,
  max_images=)` site at `dialog_service@22bb643:3760` (covered by the whole-tree rule; not a defect).
- Lab-image probes (read-only `docker exec` on `ragflow-go-app-ingestor-1`, `-B`, no cache): see R2-1.

### Findings

#### R2-1 — High
UNIT: F2 fix / §4.2 step 2 (+ pin 22)
VERDICT: FAIL (regression introduced by the v1.1 fix)
REASON: the prescribed runner (`python3 -B -m unittest` "per README 'Lab-runtime test suite'") cannot run the
vendored fork tests that `tests_required` lists, so the only backstop for behaviour/fixture/data drift is
unexecutable as written.
EVIDENCE: 537 files under `vision_sidecar/vendor/test` are pytest-style (`import pytest`, top-level `def
test_*`), 1 uses `unittest.TestCase`; the README loop (`vision_sidecar/README.md:176-178`) runs the sidecar's own
`vision_sidecar/test_*.py`, not `vendor/test/...`. Probe: `/lab-python/bin/python3 -B -m unittest
test/unit_test/rag/utils/test_symbol_lexicon.py` → `Ran 0 tests … NO TESTS RAN`, exit 5. pytest 9.0.2 exists in
`/lab-python`, but `pytest -p no:cacheprovider -q` on the same file from the `/sidecar` mount fails at collection:
`test/unit_test/conftest.py:47 os.makedirs(_LOCAL_NLTK_DATA)` → `OSError: [Errno 30] Read-only file system:
'/sidecar/vendor/ragflow_deps'` (the mount is `read_only: true`, `docker/compose.go-app.yml:33,89,133`).
Scenario: the RC-135/RC-134 update records step 2 as "run" with 0 tests (or a collection error), and the
mixed-commit tree ships with its only behavioural check never executed.
SCOPE: §4.2 step 2: name the runner (pytest, named files) and the writable location it runs from (a scratch
copy of the vendor tree, e.g. a `copy`-reconstructed root, never the read-only mount and never the directory),
require "collected N > 0, all passed" in the record; pin 22 (or the acceptance) asserts the listed files collect.
Who checks: nothing mechanical — `update` only prints the list; the record is checked by the RC acceptance
author and the reviewer of the ledger checkpoint. State that explicitly in §4.2.

#### R2-2 — Medium
UNIT: F2 fix / §4 R6 (+ pin 11c)
VERDICT: FAIL
REASON: R6's three checks (positional count, keyword names, required parameters supplied) are not Python's
binding rules and the rule does not say which callable a ClassDef/decorated def stands for.
EVIDENCE: design §4 R6 (`vendor_per_file_commit_design.md:352` ff.). Codex executed counterexamples:
`def f(x)`, `f(1, x=2)` → R6 accepts, Python `TypeError` (duplicate binding); `def f(x, /)`, `f(x=1)` → accepts,
`TypeError` (positional-only); keyword-only parameters likewise cannot be passed positionally. ClassDef "via its
`__init__`": `self` must be dropped; classes without an own `__init__` are unspecified — 49 vendored files use
`@dataclass` (e.g. `citation_attribution.py:92,101,109`, in the RC-134/136 set), 18 `NamedTuple`/`BaseModel`
classes, plus exception classes and inherited constructors: "no params" refuses every construction, "skip"
passes silently. `@overload` stacks exist (`common/data_source/google_util/util_threadpool_concurrency.py:82-128`):
the stub must not stand for the implementation. A decorator that changes the call signature (wrapper with
injected/defaulted args) gives a false refusal; `functools.partial` at module level is an `Assign` and is
skipped (consistent with "rebound → not checked"). Function-local shadowing (`def g(f): f(...)`) — "never
rebound" must mean in that scope, as R4 says "at top level" only.
Scenario: an updated importer adds `f(1, x=2)` → closure ok → `TypeError` at runtime; or a new call to a
dataclass imported from an updated module is refused (or silently passed) depending on the implementer's guess.
SCOPE: R6 text + pin 11c cells: posonly/kwonly/duplicate binding; drop the receiver; class without own
`__init__` (dataclass/NamedTuple/inherited) and decorated defs → recorded as unchecked (like `dynamic`), not
refused; overload → bind the final non-`@overload` def. §4.2's "not covered" list adds instance-method calls
(`obj.method(...)`) — R6 covers module-level names only.

#### R2-3 — Medium
UNIT: F1 fix / §4.1 (+ pin 21)
VERDICT: FAIL
REASON: `introduced = after − before` over a set of `(rule, importer, importee, name, detail)` tuples loses
occurrence identity, so a new occurrence of an existing residue violation is hidden.
EVIDENCE: design §4.1 (`:381`); residue site `vendor/rag/app/naive.py:640` (function-local import of the
undefined `ensure_mistral_ocr_from_env`, RC-140).
Scenario: an update to `naive.py` adds the same import at module scope (or a second `f(max_images=…)` call in an
importer already in the residue) → identical tuple → `introduced == []`, `CLOSURE_RESIDUE` unchanged, and the
module now fails at import. The opposite choice (line numbers in `detail`) turns every line shift in an updated
residue file into "resolved + introduced" and refuses pure residue.
SCOPE: §4.1 + pin 21: compare per-`(rule, importer, importee, name, detail)` **counts** (multiset; refuse when a
count rises), no line numbers or commit ids in the key; one pin cell adding a second occurrence of a residue
violation → refused; one cell moving a residue file whose violation is unchanged → not refused.

#### R2-4 — Medium
UNIT: F3 fix / §6 landing order
VERDICT: FAIL
REASON: commit 1 activates format-2-only `verify` while today's `update` (until commit 2) and `audit` (until
commit 3) still build format-1 entries.
EVIDENCE: `vendor_tool.py:252` builds `{"sha256", "bytes", "dirty": False}` (no `commit`); `update` writes blobs
and the manifest (`:268-271`) before `verify` (`:272`); `audit` returns `{"format": 1, … "dirty": …}` (`:143-145`).
Scenario: after commit 1 is deployed, an `update` run in the mounted checkout writes a manifest that the new
`verify` rejects after the write; every sidecar worker then refuses to start until the manifest is restored.
SCOPE: §6: commit 1 makes `update`/`audit` refuse up front on a format-2 manifest (or lands U3's entry shape
with U1); no other change.

#### R2-5 — Low
UNIT: F8 fix / §5 step 2, main-branch alternative
VERDICT: FAIL (doc)
REASON: the alternative "empty conversion list, then `update --commit 20f1a44f6 --path …symbol_lexicon.py
--path …test_symbol_lexicon.py`" is refused by §3.1 step 3: both entries keep `lab_change.fork_sha256 =
blob(22bb643)` and the fork blob at `20f1a44f6` differs, so `update` demands `--retire-lab-change`.
EVIDENCE: design §3.1 step 3 second bullet (`:253-256`) vs §5 step 2 alternative.
SCOPE: add `--retire-lab-change` for both paths to the §5 alternative command.

### Stated, not findings

- `tests_required` / "not deployed until recorded": not mechanically enforceable; the design says the tool cannot
  run the lab image. Acceptable once R2-1 makes the run executable and §4.2 names who checks.
- `--convert` preconditions (F8): the four per-entry checks plus "refuse, nothing written" close the r1
  scenario; unstated but implied refusals (path not in the manifest, duplicate `--convert`) belong in pin 17b.
- Landing commit 1 + recreate: consistent with §1.3 and the RUNNING-task rule; directory bind mounts, so no
  inode issue. Commits 2–4 change no manifest byte.
- `dynamic_exporters` makes every name imported from `agent/component` a permanent pass — acceptable, recorded.

### Round-1 closure

| Finding | Status |
|---|---|
| F1 | Closed (existing residue no longer blocks updates); new defect R2-3 |
| F2 | Not fully closed: R6 catches the cited `max_images` drift; R2-1 (test run unexecutable) and R2-2 |
| F3 | Closed for the oracle writer and `provenance`; new landing defect R2-4 |
| F4 | Closed |
| F5 | Closed |
| F6 | Closed |
| F7 | Closed |
| F8 | Closed; R2-5 is a doc slip in the alternative path |
| F9 | Closed |
| F10 | Closed |
| F11 | Closed; R2-2/R2-3 need additional cells |

### Verdict

SHIP WITH FIXES (design). R2-1 is binding before §4.2/U4 is implemented; R2-2, R2-3, R2-4 are bounded text +
pin-cell fixes; R2-5 is one command line. Codex verdict: SHIP WITH FIXES.

Remaining risk: R2-1, R2-2, R2-3 are regressions introduced by the v1.1 fixes (new design text); R2-4 is an
inherited ordering hole the v1.1 landing order did not close. Pre-existing: the RC-140 residue
(`ensure_mistral_ocr_from_env`) and the other nine residue violations (fork code). Behaviour, fixtures,
JSON data and instance-method signatures at mixed commits rest on the §4.2 test run alone. Round cap reached:
the operator decides between folding these fixes without a third review and recording them as binding on the
code review of U4/U6.
