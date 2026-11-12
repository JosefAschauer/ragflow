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
