# Vendor manifest: a fork commit per file — design v1.2

Date 2026-11-12. Designer: Claude (Fable 5.1). Status: DESIGN, not implemented; no code, container or
config was changed. Operator ruling 2026-11-12: "proceed with the cleaner design".
Implemented 2026-11-14 on `lab/inv234-revendor` (`1ec4ce2d1`, `d026cf940`, `05f7c25de` and the docs commit; Q1-Q4
resolved as recommended: migrate on this branch, delete `copy`, RC-134/136 not in this unit, no file removal);
record in `go_migration_execution.md`.
v1.1 folds sol review r1 (`review_vendor_per_file_commit_r1.md`, SHIP WITH FIXES): F1 closure refuses only
what an update introduces, the residue is recorded (§4.1); F2 R6 call-shape check and the required
recorded lab-image test run (§4, §4.2); F3 landing order (§6); F4 `__all__` is not a binding; F5 dotted
attribute chains; F6 the closure record lives outside the manifest; F7 per-entry ancestry; F8 migration
takes an explicit conversion list; F9 mutant O3; F10 three §1 rows; F11 pin cells.
v1.2 folds round 2 (last round; operator: fold, no third review, binding on the U4/U6 code review):
R2-1 the §4.2 run is pytest on named files from a writable scratch copy inside the lab image, record
"collected N > 0, all passed", named checkers; R2-2 R6 follows Python's binding rules and records what it
cannot check; R2-3 the residue comparison is a multiset; R2-4 commit 1 lands the format-2 entry shape in
every writer; R2-5 the main-branch alternative names `--retire-lab-change`; pin 17b gains two refusals.
§11 is the binding list for the code review.

Goal: `vision_sidecar/vendor_tool.py` records the fork commit **per vendored file**, so a fork fix can be
re-vendored for a few files at a newer fork commit without moving the whole tree and without recording
it as a lab change. The stopgap of today (RC-135, worktree `/home/jo/rf/ragflow_go-inv234`, branch
`lab/inv234-revendor`, commit `bbecac5b5`) recorded two byte-exact fork blobs of `20f1a44f6` as lab
changes over base `22bb643`; the next cases (RC-134/RC-136, `vision_pipeline.py` and
`citation_attribution.py` at `20f1a44f6`) drag the inv-231 evidence-unit closure along and would make
that stopgap a lie about provenance.

Rules named for every unit, pin and review of this design: impact enumeration first (CodeGraph CLI,
then Serena for callbacks; grep for literals and prose); one path, no dual manifest formats kept for
compatibility (the manifest is migrated once); nothing hidden; `python3 -B` always; never host pytest
over `vision_sidecar/` as a directory; `/home/jo/rf/ragflow_p1` is read-only (`git show/log/diff`).

## 0. Hard facts verified in this session

- Manifest `vision_sidecar/manifest.json`: top-level keys `dependencies, excluded, files, format (1),
  runtime_resources, source_head (22bb643314478d4399b6a19b410c611ae38dfbf5)`; 1331 entries with keys
  `bytes, dirty, sha256` and, on 13 entries, `lab_change {fork_sha256, plan, reason, register}`.
- All 1318 plain entries' `sha256` equal `sha256(git show 22bb643:<name>)` in `ragflow_p1`; all 13
  `lab_change.fork_sha256` equal the `22bb643` blob digest (checked file by file this session).
- The RC-135 stopgap (`ragflow_go-inv234`, `bbecac5b5`): `rag/utils/symbol_lexicon.py` and
  `test/unit_test/rag/utils/test_symbol_lexicon.py` have `sha256 == sha256(git show 20f1a44f6:<name>)`
  and `fork_sha256 == 22bb643 blob`; `test_vendor.LAB_CHANGES` there lists 15 entries.
- `vision_sidecar/vendor/` is tracked in the lab repository (1331 tracked files). A fresh checkout
  carries the vendor; `copy` into "a fresh checkout with no vendor directory" is not a live path.
- `copy` is already unusable while any lab change exists: it requires `audit(source) == manifest`
  (`vendor_tool.py:334`), and `audit` never emits `lab_change`.
- The brief's "generator.py" is `rag/prompts/generator.py` (present at both commits, +178 lines
  between them); `api/db/services/generator.py` has never existed in the fork (see §10).
- Fork range `22bb643..20f1a44f6`: 57 allowlisted files changed (13900+/1485-), including new
  modules `api/db/services/evidence_units.py`, `grounding_fragments.py`, `grounding_waves.py`,
  `common/llm_call_kind.py`, new prompts `rag/prompts/grounder_unit_locator.md`,
  `prior_section_unit_header.md`, `section_note_units.md`, `section_unit_block.md`, and 20 new
  `test/unit_test/...inv231.py` files.
- Name-level evidence for the closure rule (§4): `vision_pipeline.py@20f1a44f6` imports
  `GROUNDER_UNIT_LOCATOR_TEMPLATE` from `rag.prompts.generator`; the module exists at `22bb643` but
  that top-level name does not (0 definitions at 22bb643, 1 at 20f1a44f6). The current
  `dependencies()` check is module-level and would pass; the vendored sidecar would fail at import.
  `citation_attribution.py@20f1a44f6` imports `canonical_artifact_label` (evidence_contract) and
  `extract_artifact_labels` (follow_up): both exist at 22bb643, so a name-level check passes there.
- `rag/prompts/generator.py:955` (20f1a44f6): `GROUNDER_UNIT_LOCATOR_TEMPLATE = load_prompt(
  "grounder_unit_locator")` — prompt files are resources loaded by string name, invisible to AST
  imports. The loader is `rag/prompts/template.py:8` (`load_prompt(name)`:
  `os.path.join(PROMPT_DIR, f"{name}.md")`, `PROMPT_DIR = os.path.dirname(__file__)`): only `.md`
  files next to `template.py`, no environment override, no other extension.
- RC-135 closure at mixed commits, proven by hand for §5 step 2: `rag/utils/symbol_lexicon.py` and
  `test/unit_test/rag/utils/test_symbol_lexicon.py` have no local-import delta between `22bb643` and
  `20f1a44f6`; the 18 importer sites of `rag.utils.symbol_lexicon` at `22bb643` (`vision_pipeline.py:61`,
  `rag/graphrag/general/extractor.py:280,295`, `rag/nlp/search.py:1573`, `rag/utils/corpus_coverage.py:9`,
  `symbol_classifier.py:387`, `symbol_recognizer.py:128,420`, `rag/visual_graph_harvest.py:70` and nine
  test files) take only `get_symbol_lexicon`, `SymbolLexicon` or the module; the top-level binding set
  of `symbol_lexicon.py` is identical at both commits (`DomainMap, SymbolLexicon,
  COMPOUND_FRAGMENT_MAX_LEN, _PARENTHETICAL_RE, _ambiguity_key, _default_symbol_map_dir,
  get_symbol_lexicon, _iter_symbol_map_paths, _surface_key`).
- Closure residue of the base tree (review r1 F1, R2 approximation over the vendor at `22bb643`): 10
  name-level violations exist today and must not block updates — `api/apps/canvas_app.py` and
  `api/apps/restful_apis/agent_api.py` `from agent.component import LLM` (bound by
  `globals()[name] = obj`, `agent/component/__init__.py:43`, non-literal `__all__` `:48`);
  `rag/app/naive.py:640` and `rag/flow/parser/parser.py:584` function-local `from
  api.db.joint_services.tenant_model_service import ensure_mistral_ocr_from_env`, defined nowhere in
  the fork at 22bb643, 20f1a44f6 or HEAD — register **RC-140** (`production_bug_register.md:2781`,
  commit `03567df45`); `rag/graphrag/general/smoke.py` (3) and `rag/graphrag/light/smoke.py` (1)
  importing `update_graph`/`with_resolution`/`with_community`; `test/.../test_wiki_incremental.py` (2)
  `CONCEPT_MIN_CLAIMS`/`CONCEPT_MIN_SOURCES`. The exact list is fixed by U4's first run and pinned (§7 pin 21a).
  U4's first run (commit `d026cf940`, `test_vendor.CLOSURE_RESIDUE`, 11 keys; after code review r1 every count
  is 1 except `rag.svr.jina_server`, imported at two sites of `rag/llm/chat_model.py`): the 8 name sites above
  without the two `agent.component` imports (`agent/component/__init__.py` is a dynamic exporter, so names from it
  are never violations); the 2 known module gaps (`deepdoc.vision.dla_cli`, `rag.svr.jina_server`); and one R6
  finding, `dataset_skill_generator.py` passing `clustering_threshold`/`clustering_ratio` to the RAPTOR constructor,
  which has neither (register **RC-141**).
- Signature drift under an unchanged name (review r1 F2, verified): `dialog_service.py@22bb643:2004-2010`
  calls `_prompt_image_ids(..., max_images=...)` while `vision_pipeline.py@20f1a44f6:5775` has no
  `max_images`; `dialog_service.py@22bb643:3561-3563` calls `_selected_prompt_image_ids(...,
  max_images=...)` while `vision_pipeline.py@20f1a44f6:2575` names the parameter `max_units`. An AST
  probe lists 11 names `dialog_service` imports from `citation_attribution`/`generator`/`vision_pipeline`
  whose signatures differ between the commits. Name-existence checks (R1–R5) pass on all of them.
- Dotted attribute chains (F5): `vendor/common/settings.py:30-34` `import rag.utils.es_conn` … and
  `:433-457` `rag.utils.es_conn.ESConnection()`. Non-literal prompt loads (F6):
  `vendor/rag/app/resume.py:203` `load_prompt(f"{name}{suffix}")`; `dynamic_import_files` (37 entries)
  records only `import_module`/`__import__` sites (`vendor_tool.py:123`) and does not list `resume.py`.
- Manifest readers at runtime hold the whole-manifest digest for the process lifetime (§1, Go rows);
  Python producers recompute it per worker process. `validate.go:201` refuses a result whose
  `provenance` (`fork_commit`, `manifest_sha256`) differs from what Go loaded at start.

## 1. Enumeration — every reader and writer of the manifest and of `source_head` / `fork_sha256` / `lab_change`

Method: `grep -rn` over `*.py *.go *.md *.yml` (RTK-filtered output re-run with `rtk proxy grep`),
CodeGraph `explore` (the MCP tool, not the CLI; same index) for `LoadFactoryCatalog`, `Provenance`,
`ProcessSidecar`. The CodeGraph index lists the 9 callers of `LoadFactoryCatalog` including
`newForkRunner` (`fork_document.go:80`) and `startForkAdmission` (`fork_admission.go:45`); G1 and G3
were also found by the `rtk proxy grep` sweep of `manifest.json` over `internal/` (an earlier index
state listed only 7, review r1). Serena `find_referencing_symbols` was not run: no
Go reader passes the manifest through a callback or method value (every reader is a direct
`os.ReadFile` + `json.Unmarshal` at process start). Rule for the implementer and every reviewer of
this change: CodeGraph callers **plus** the literal grep for `manifest.json`; neither alone is complete.
Excluded as unrelated manifests: `internal/forkquery/labdata/{export,importer}.go` and
`fakes_test.go:480` (the lab-data export manifest, `format` string + `qdrant_image`),
`vision_sidecar/harness/{oracle_export,q1e_data_gates}.py` and
`docs/.../q1e3/step0_probe.py` (the gate-V oracle recording and the prod export manifest),
`internal/ingestion/component/chunker/tool-py/capture_golden.py` (`_manifest.json` parity capture).
Generated copies under `.runtime/q1e/oracle/<key>/vision_sidecar/*` (gitignored) are rebuilt by
`materialise_oracle` from the tracked tree and are not separate readers.

### 1.1 Writers

| # | Writer | What it writes | Evidence |
|---|---|---|---|
| W1 | `vendor_tool.audit` | a whole manifest at the source's `HEAD`: `format 1`, `source_head`, every entry `{sha256, bytes, dirty}`, `dependencies`, `excluded`, `runtime_resources` | `vision_sidecar/vendor_tool.py:135-148`; CLI `:314-321` (`open("x")`, never overwrites) |
| W2 | `vendor_tool.plan_update` / `update` | the whole `files` block rebuilt `{sha256, bytes, dirty: False}` for every allowlisted file in the commit's tree, one `source_head = commit`, `dependencies` recomputed; refuses on any `lab_change` without `--allow-lab-change` (`:206-209`), on a dirty record (`:204`), on any other allowlisted file not equal to the commit's blob (`:247-251`), on a vendored file absent from the commit (`:253`) | `vendor_tool.py:196-274`; argparse `:304-326` |
| W3 | `vendor_tool.record_lab_changes` | on named entries: new `sha256`/`bytes` from the working file, `lab_change {fork_sha256 (kept if present), plan, reason, register}`; `dependencies` recomputed; verifies | `vendor_tool.py:277-301` |
| W4 | `harness/q1e_prodbug.materialise_oracle` | an **oracle** manifest (another directory, never the tracked one): lab-changed entries replaced by `{bytes, dirty, sha256}` of the fork blob found in the lab repo's history by `fork_sha256`, `lab_change` dropped, `dependencies` recomputed | `vision_sidecar/harness/q1e_prodbug.py:561-630` (`git_blob_for` `:548-558`) |
| W5 | `docs/.../rc128/mutate.py` | re-records the RC-128 lab changes through W3 (audit-time mutation script) | `docs/develop/audits/vision_critical_path_20261018/rc128/mutate.py:49-53` |
| W6 | test fixtures that build miniature manifests `{sha256, bytes[, dirty]}` + `dependencies` without `source_head` | `vision_sidecar/test_vendor.py:17-25` (`miniature`), `:196-200` (`audit` of a throwaway repo), `vision_sidecar/test_q1e3_prodbug.py:752-765` (`make_repo`) |
| W7 | `harness/q1e3_prodbug_mutation_check.record` | rewrites `sha256`/`bytes` of one entry in a scratch copy (keeps other keys: format-2 compatible) | `vision_sidecar/harness/q1e3_prodbug_mutation_check.py:439-447` |
| W8 | `test_fork_settings_golden.revendored` | rewrites `files[rel].sha256` in a scratch copy (keeps other keys) | `vision_sidecar/test_fork_settings_golden.py:326-335` |
| W9 | mutation driver, mutant O3 | quotes the oracle writer's exact text (`"dirty": entry.get("dirty", False)`), so U7's change of that text must update O3 in the same commit | `vision_sidecar/harness/q1e3_prodbug_mutation_check.py:243-246` vs `harness/q1e_prodbug.py:581-582` |

### 1.2 Readers — Python, runtime (inside the lab containers; the fork repository is not visible there)

| # | Reader | Fields | Evidence |
|---|---|---|---|
| R1 | `lab_imports.activate` | whole manifest → `vendor_tool.verify` (`files[*].sha256/bytes`, `dependencies`) at **every** sidecar process start | `vision_sidecar/lab_imports.py:36-38`; `verify` `:151-172` |
| R2 | `canonical_bootstrap` (3 sites) | `source_head` → `provenance.fork_commit`; raw bytes → `provenance.manifest_sha256` | `vision_sidecar/canonical_bootstrap.py:429-432, 542-555, 597-602` |
| R3 | `canonical_admit.AdmitWorker` | same pair, once per worker instance | `vision_sidecar/canonical_admit.py:125-127` |
| R4 | `canonical_validate` | same pair | `vision_sidecar/canonical_validate.py:239-250` |
| R5 | `canonical_answer` | same pair | `vision_sidecar/canonical_answer.py:263, 315-316` |

### 1.3 Readers — Go (api / ingestor / admin; read once at process start, held for the process lifetime)

| # | Reader | Fields | Evidence |
|---|---|---|---|
| G1 | `newForkRunner` (ingestor) | `source_head` → `Provenance.ForkCommit`; `sha256(bytes)` → `Provenance.ManifestSHA256`; `files["conf/llm_factories.json"].{bytes,sha256}` via `LoadFactoryCatalog` | `internal/ingestion/service/fork_document.go:67-80, 125`; cached in `e.fork` (`:51`) |
| G2 | `startForkRetrieval` (api) | `source_head` non-empty check; `LoadFactoryCatalog` | `internal/server/api/fork_retrieval.go:131-144` |
| G3 | `startForkAdmission` (api) | `LoadFactoryCatalog` | `internal/server/api/fork_admission.go:41-48` |
| G4 | `wireForkModels` (api) | `LoadFactoryCatalog` | `internal/server/api/fork_models.go:25-32` |
| G5 | `abstain.Wire` (forkeval) | `LoadFactoryCatalog` | `internal/forkeval/abstain/wire.go:110-117` |
| G6 | `forkrun.LoadFactoryCatalog` | decodes only `files{<name>: {bytes, sha256}}`; unknown keys ignored | `internal/ingestion/forkrun/factorycatalog.go:39-62` |
| G7 | `visioncanonical.Validate` | compares `Result.Provenance {fork_commit, manifest_sha256}` with `Expected.Provenance` from G1 | `internal/visioncanonical/validate.go:195-203`; struct `transport.go:47-50` |

Consequence (memory note confirmed): any byte of `manifest.json` changing invalidates the
`manifest_sha256` G1 holds versus what R2–R5 recompute → every canonical result is `ErrResult` until
api/ingestor/admin are recreated (bind mounts `docker/compose.go-app.yml:33, 89, 133`,
`/sidecar` read-only). The migration (§5) and every later `update` need that recreate.

### 1.4 Readers — Go tests and harnesses

| # | Reader | Fields | Evidence |
|---|---|---|---|
| T1 | `TestFactoryCatalogIsTheVendoredFile` | real manifest via G6 | `internal/ingestion/forkrun/chatmodel_test.go:440-444` |
| T2 | route golden/embedding worlds | real manifest via G6 | `internal/forkquery/route/golden_test.go:727-731`, `embedding_test.go:29-33` |
| T3 | manual record/replay tests | `source_head`, `sha256(bytes)`, G6 | `internal/ingestion/forkrun/record_manual_test.go:197-207`, `vision_replay_manual_test.go:366-376` |
| T4 | fixed provenance constants (stale `d0cfeec38`, not read from the file) | none | `internal/ingestion/forkrun/runner_test.go:375-376`, `internal/ingestion/service/fork_redelivery_test.go:211-212` |

### 1.5 Readers — Python tests and harnesses (host and lab image)

| # | Reader | Fields | Evidence |
|---|---|---|---|
| P1 | `test_vendor.VendorTests` | real manifest: `verify`, `lab_change` set == `LAB_CHANGES` (13; 15 on `lab/inv234-revendor`), `fork_sha256`, `register`, `set(lab_change) == LAB_CHANGE_KEYS` | `vision_sidecar/test_vendor.py:27-34, 36-74` |
| P2 | `test_vendor.UpdateTests` | `update` results: `source_head`, 5 entries, `dirty` all False, refusals "Lab-changed files need an explicit decision", "Unlisted new file", "Unlisted file differs", "missing from commit", "Executable", "Blob hash mismatch", "Links and special", `--no-optional-locks` | `test_vendor.py:180-352` |
| P3 | `test_q1e3_prodbug` oracle tests | `lab_change.fork_sha256`, `source_head` (metadata-only change yields another tree), oracle has no `lab_change` | `vision_sidecar/test_q1e3_prodbug.py:740-850` |
| P4 | `harness/q1e3_prodbug_mutation_check` | names `vendor_tool.py` among mutation targets | `vision_sidecar/harness/q1e3_prodbug_mutation_check.py:39` |
| P5 | `test_fork_settings_golden` + `gen_fork_settings_golden` | `source_head` → golden header `manifest_source_head`; `files[rel].sha256`, `.get("dirty")` as the regenerate trigger | `vision_sidecar/test_fork_settings_golden.py:79`; `harness/gen_fork_settings_golden.py:108-125, 2033-2034`; golden `internal/.../testdata/fork_settings_golden.json` |
| P6 | `gen_retrieval_goldens` | `source_head` → `vendored_source_head` in `q1_retrieval_goldens.json` | `vision_sidecar/harness/gen_retrieval_goldens.py:1625` |
| P7 | canonical tests | `source_head == provenance.fork_commit` | `test_canonical_admit.py:241`, `test_canonical_validate.py:294` |
| P8 | `test_prodbug_qdrant_fork`, `test_prodbug_evidence_text`, `test_fork_embedding_check`, `test_canonical_answer`, `test_vendored_inv171` | prose/asserts about `lab_change` absence or the fork digest of a named file | `test_prodbug_qdrant_fork.py:27`, `test_prodbug_evidence_text.py:25`, `test_fork_embedding_check.py:34`, `test_canonical_answer.py:2028` |
| P9 | `pyrightconfig*.json` | list `vendor_tool.py` among checked files | `vision_sidecar/pyrightconfig.json`, `pyrightconfig.lab.json` |
| P10 | `gen_embedding_check_golden` | `files[SOURCE].sha256` as the regenerate guard | `vision_sidecar/harness/gen_embedding_check_golden.py:115-119` |
| P11 | `fork_retrieval.go` log label | logs `fork_commit` (label only) | `internal/server/api/fork_retrieval.go:229` |

### 1.6 Documentation that states the format or the commands

`vision_sidecar/README.md:228-280` ("Source and reproducibility": allowlist, `audit`/`copy`/`verify`
commands, "Copy refuses changed source HEAD"); `docs/develop/go_lab_rebase_prompt.md:51-70`
(provenance paragraph, `lab_change` keys, `update` refusal, `--allow-lab-change`, oracle);
`docs/develop/vision_vendor_2026-10-02.md` (original copy trial); `docs/develop/production_bug_register.md:2732-2762`
(RC-132..136, the RC-135 stopgap); the `revendor_r34/r35/r36*.md` audits (historical, not
updated); `.claude/CLAUDE.md` (sidecar verification commands); `docs/develop/go_migration_execution.md`
(ledger checkpoint to add).

## 2. Format 2

```jsonc
{
  "format": 2,
  "source_head": "22bb643314478d4399b6a19b410c611ae38dfbf5",   // the BASE commit
  "files": {
    "rag/utils/symbol_lexicon.py": {
      "commit": "20f1a44f6…40hex",   // the fork commit whose committed blob these bytes are
      "bytes": 57982,
      "sha256": "9d82d00f…"
    },
    "deepdoc/parser/pdf_parser.py": {
      "commit": "22bb6433…",          // the fork commit the lab change was made over
      "bytes": 1234, "sha256": "d5a7888c…",
      "lab_change": {"fork_sha256": "fab6e8c4…", "plan": "...", "reason": "...", "register": ["RC-128"]}
    }
  },
  "dependencies": {...}, "excluded": "...", "runtime_resources": [...]
}
```

Decisions:

- **`commit` on every entry**, 40-hex, always a commit of the fork repository that contains the
  entry's committed blob: `sha256(git show commit:name) == sha256` for a plain entry, `==
  lab_change.fork_sha256` for a lab change. Short ids are resolved by `update` and stored long.
- **`source_head` stays** (name and position: 11 readers in §1 use it) and means the **base commit**:
  the commit of the last whole-tree update. Invariant B (checked by `update` and `provenance`, which
  have git): every `entry.commit` is `source_head` or a descendant of it (`git merge-base
  --is-ancestor source_head commit`). Files only move forward from the base. `fork_commit` in the
  provenance pair therefore names the base; the exact mixture is identified by `manifest_sha256`,
  which G7 compares too — `fork_commit` alone no longer identifies the code, and the docs say so.
- **`dirty` is removed.** Every format-2 blob is a committed blob (`git show`), so `dirty` can never
  be true; `audit` reads `git show <commit>:name` (`--commit`, default `HEAD`), not the working tree. Readers that tolerate absence:
  P5 (`.get("dirty")`), W4 (`.get("dirty", False)` → drop the key). Readers that assert it: P2
  (`test_vendor.py:241`) → replaced by the commit pin.
- **Lab change**: keeps `fork_sha256` (the blob at `entry.commit`) and gains nothing new;
  `record_lab_changes` leaves `commit` untouched. Retiring a lab change is only ever done by
  `update --retire-lab-change <path>` (§3), which replaces the entry by the plain fork blob at the
  named commit.
- **No format-1 path.** `verify`, `update`, `provenance`, `copy` refuse `format != 2` with
  `Manifest format 1 is not supported; migrate it (vendor_per_file_commit_design.md §5)`. The
  migration is a one-shot script under this audit directory, run once, not a tool action.

## 3. Commands

All actions keep `--manifest` and the allowlist, link, mode, metadata-review and blob-id checks of
today (`safe_name`, `regular`, `review_metadata`, `git_blob_id`, `--no-optional-locks`).

### 3.1 `update --source <fork> --commit <C> --path p [--path q …] [--retire-lab-change p]`

Only the named paths change. Steps, in order, all before any write (`plan_update` stays a pure
planner returning `(new manifest, {path: blob})`):

1. `verify(root, manifest)` (offline, as today); refuse `format != 2`.
2. Resolve `C` to 40-hex; refuse if `C` is not a descendant of `source_head` (invariant B):
   `Commit <C> is not a descendant of the base <source_head>`. Then, for every named entry (every
   entry under `--all`): `git merge-base --is-ancestor entry.commit C`, else `File <path> is at
   <entry.commit>, which <C> does not descend from (backward or sideways move)` (F7). `C ==
   entry.commit` is allowed (a no-op for that entry, reported as `unchanged`).
3. For each named path: allowlisted; present in `C`'s tree as a regular `100644` blob (refusals as
   today); `git show C:path` with blob-id check; `review_metadata`.
   - If the entry carries `lab_change` and `sha256(git show C:path) == lab_change.fork_sha256`
     (the fork did not touch the file since the lab change was made): keep the lab bytes and the
     `lab_change`, set `commit = C`. Provenance is unchanged — the lab fix still sits over the same
     fork blob — so no decision is needed (the r36 precedent: nine lab changes re-recorded while
     only two fork digests had moved).
   - If the entry carries `lab_change` and the fork blob at `C` differs from `fork_sha256`, and the
     path is not named by `--retire-lab-change`: `Lab-changed file needs an explicit decision:
     <path> (register …): the fork moved it at <C>; re-run with --retire-lab-change <path> to replace
     the lab bytes by the fork blob at <C>`. The blanket `--allow-lab-change` is deleted.
   - `--retire-lab-change p` without `--path p` (or `--all`) is an argparse error; naming it for a
     path whose fork blob at `C` still equals `fork_sha256` is refused too (`nothing to retire`), so a
     lab fix is never dropped by accident.
   - A path not in the manifest is a **new** entry (allowed; this is how the closure's new modules
     and prompts are vendored).
4. Build the candidate manifest: named entries become `{commit: C, bytes, sha256}` (no `lab_change`,
   except the kept-lab-change case of step 3); every other entry is unchanged, `commit` included;
   `source_head` unchanged. `--all` (instead of `--path`) expands to every allowlisted file of `C`'s
   tree, applies step 3 to each (kept lab changes stay, moved ones need `--retire-lab-change`),
   refuses on a vendored file absent at `C` (as today, `missing from commit`), and is the **only**
   way `source_head` moves: after `--all`, `source_head := C`. A per-file run never moves the base,
   even when it happens to leave every entry at `C`. This keeps the r34-style whole-tree re-vendor
   one command.
5. Scratch copy of the vendor with the new blobs; `dependencies()` recomputed; **closure check (§4)**
   on the scratch tree; refuse with the §4 messages.
6. The "Unlisted new file in commit" and "Unlisted file differs from commit" sweeps are deleted:
   under per-file commits the rest of the tree is expected to differ from `C`. What replaces them
   is `audit` (§3.4) for the overview and the closure check for correctness.

Then write (as today: `replace_file` per blob, manifest last), `verify`, and print
`{source_head, updated, new, retired, unchanged, missing_local_imports, closure: {introduced: [],
residue: [...], dynamic_exporters: [...], dynamic_prompt_loads: [...]}, tests_required: [...]}`.
`tests_required` is the list of vendored test files of the updated modules and of every importer the
reverse passes (R3, R4, R6) touched; §4.2 makes running them a required, recorded step.

Deletion of a vendored file (a fork file removed at `C`) stays out of scope: refuse `Not in commit`
as today; the operator question in §9 covers an explicit `--remove` later.

### 3.2 `verify [--manifest]` — unchanged in substance, offline

Runs in every sidecar process start (R1) where the fork repository is not mounted, so it stays
hash-only: file set, bytes/sha256 per entry, dependency closure; it **ignores** `commit` beyond the
shape check (`format == 2`, every entry has a 40-hex `commit`). Miniature fixtures in tests (W6)
that have no `commit` must add one; the oracle manifest (W4) keeps the entries' `commit`.

### 3.3 `provenance --source <fork> [--path p …]` — new, host only

Per-file check against the fork: for every entry (or the named ones) `git show entry.commit:name`
exists, its blob id equals the tree entry, and `sha256(blob)` equals `entry.sha256` (plain) or
`entry.lab_change.fork_sha256` (lab change); invariant B for every `commit`. Prints
`{checked, lab_changes, commits: {<commit>: n}}`; refuses with `Provenance: <name> is not the blob
of <commit> (sha256 …, expected …)`. This is the "verify per file against its own commit's blob" of
the brief, kept out of `verify` so the containers' start-up check needs no git.

### 3.4 `audit --source <fork> [--commit <C>, default HEAD] [--manifest]` — reshaped

With `--manifest` present (the normal case): a **status report** of the fork tree at `C` against
the manifest, per allowlisted file: `ahead` (fork blob at `C` differs from the entry's fork digest),
`same`, `new` (allowlisted at `C`, not vendored), `removed` (vendored, absent at `C`), `lab_changed`
(entry carries `lab_change`; shows whether the fork blob at `C` equals `fork_sha256`, i.e. the lab
fix is still unported). This is what picks `--path` sets. Without a manifest (`--manifest` naming a
nonexistent file): writes a fresh format-2 manifest of `C` with every `commit = C`, `open("x")` as
today — the bootstrap path and the `UpdateTests.setUp` fixture.

### 3.5 `copy --source <fork>` — reconstruction from per-file commits

Writes every entry from `git show entry.commit:name` (blob id and sha256 checked), into a
nonexistent vendor root, then `verify`. Entries with `lab_change` cannot be reconstructed from the
fork: `copy` refuses when any exists (`copy reconstructs fork blobs only; <n> lab changes are in the
lab repository's history (git checkout of vision_sidecar/vendor)`) unless `--oracle`, which writes
the fork blob and a manifest without `lab_change` — the same tree `materialise_oracle` builds. The
`audit(source) == manifest` precondition is deleted (it cannot hold with lab changes and is
meaningless at mixed commits). See §9 Q2 on whether `copy` survives at all.

## 4. The static-import closure at mixed commits

Why: after a per-file update, file `f` is at `C` while its importers and importees may be at
`source_head`. `dependencies()` proves only that imported **modules** exist. The motivating case
proves this is not enough (§0: `GROUNDER_UNIT_LOCATOR_TEMPLATE`).

Rule (computed on the scratch tree in `plan_update` step 5, over the whole tree, both directions;
**refused only for violations the update introduces**, see §4.1):

- **R1 module**: every static local import (`import a.b`, `from a.b import x`, relative forms
  resolved as today) of every vendored `.py` names a vendored module or package — as today, with one
  change: a module that is **absent from the vendor but present at `C`** is refused, not recorded:
  `Closure: <f>@<C> imports <a.b>, present in the fork at <C> but not vendored; add --path <a/b.py>`.
  A module absent from both stays a recorded `missing_local_imports` gap (the two known ones).
- **R2 name, forward**: for `from a.b import x` where `a.b` is a vendored module: `x` is a
  top-level binding of `a.b`'s vendored AST (FunctionDef/AsyncFunctionDef/ClassDef, Assign/AnnAssign
  targets, `Import`/`ImportFrom` aliases, including bindings inside top-level `if`/`try`/`with`
  bodies) or a submodule file `a/b/x.py` / `a/b/x/__init__.py`. A literal `__all__` is **not** a
  binding (F4: `from m import NEW` raises `ImportError` when `m` only lists `NEW` in `__all__`); it is
  used solely to expand `from m import *` in the importer. Refusal: `Closure: <f>@<cf> imports <x>
  from <a.b>, which the vendored <a/b.py>@<cb> does not define`. Relative imports resolve by `level`
  as `dependencies()` does today (`vendor_tool.py:120`); function-local imports are seen (`ast.walk`).
- **R3 name, reverse**: the same rule applied to every importer `g` of an updated file: a name `g`
  imports from `f` must still be bound in `f`'s new AST. Refusal: `Closure: vendored <g>@<cg>
  imports <x> from <f>, which <f>@<C> no longer defines`.
- **R4 attribute**: for `import a.b as m` / `from a import b` where `b` is a module, every
  `m.<attr>` / `b.<attr>` attribute read in that file whose base `Name` is bound by that import and
  never rebound at top level is checked against the module's top-level bindings; and (F5) for a plain
  `import a.b.c`, every attribute chain `a.b.c.<attr>` is resolved by its **longest vendored module
  prefix** and the next attribute is checked against that module's bindings
  (`common/settings.py:30-34` + `:433-457`: `rag.utils.es_conn.ESConnection`). Refusal text as R2.
- **R6 call shape** (F2, R2-2): for every name `f` imported by `g` from a vendored module `m`, every
  call `f(...)` in `g` whose callee `Name` is bound by that import and not rebound **in the scope of
  the call** (module scope for module-level calls; a function parameter or local assignment of the
  same name shadows it and the call is not checked) is bound against the callable `f` stands for in
  `m@cm`, using **Python's binding rules** (`inspect.Signature.bind` semantics, implemented over the
  AST): positional arguments fill positional-only then positional-or-keyword parameters in order, else
  `*args`, else refuse (too many positional); a keyword argument must name a positional-or-keyword or
  keyword-only parameter (never a positional-only one) and must not re-bind a parameter already
  filled positionally (duplicate binding), else `**kwargs`, else refuse; keyword-only parameters
  cannot be filled positionally; every parameter without a default must be bound unless the call
  uses `*`/`**` unpacking, in which case only keyword names and positional-only violations are checked.
  What `f` stands for: a FunctionDef/AsyncFunctionDef; for an `@overload` stack the **final
  non-`@overload`** def; for a ClassDef with its own `__init__` that method with the receiver (`self`)
  dropped. **Recorded as `unchecked`, never refused** (listed in the closure output like
  `dynamic_exporters`): a ClassDef without an own `__init__` (dataclasses — 49 vendored files,
  `citation_attribution.py:92,101,109` among them —, `NamedTuple`, `BaseModel`, exception classes,
  inherited constructors), a def or class carrying any decorator other than `@overload`/`@staticmethod`
  /`@classmethod` (a wrapper may change the call signature), a `functools.partial` or any other
  module-level `Assign` (already "rebound → not checked"), and a name whose module is a dynamic
  exporter. Not covered at all (stated in §4.2): instance-method calls `obj.method(...)` — R6 binds
  module-level names only. Both directions: an updated importer against unchanged importees, and
  unchanged importers against an updated importee. Refusal: `Closure: <g>@<cg> calls <f>(<args>) from
  <m>@<cm>: <reason>` (e.g. `keyword max_images is not a parameter (max_units)`, `x bound twice`,
  `x is positional-only`). The residue key's `detail` is the reason without the importee's parameter
  list (`keyword max_images is not a parameter`, `too many positional arguments (3 given)`): the list
  stays in the message only, so an unrelated signature change of an importee that carries residue keeps
  the key (code review r1 F1). Names reach R4/R6 through a package that binds its submodule (`from .
  import b`), through function-local relative imports and through star imports (r1 F2-F4); the files
  those checks resolve against, re-exports included, feed `tests_required` (r1 F5). R1 counts per import
  site, and a residue module that exists in the fork at `C` is demanded (r1 F6). A star-bound name
  resolves through the last star import that exports it (`__all__` respected), and every module a
  re-export chain passes through feeds `tests_required` (r2 R2-1, R2-2, R2-4). Recorded gap (r2 R2-3):
  `submodule()` takes `b` for the submodule when the package binds it only by `from . import b`, even if
  an earlier `from .impl import *` in that `__init__` already bound a same-named function (Python then
  keeps the function); the check then fails closed (a false attribute/call violation). No vendored
  `__init__.py` star-imports (the two star importers, `deepdoc/vision/ocr.py` and `recognizer.py`, are
  not packages), so nothing reaches it today. The worked example below names the `dialog_service` sites (a third
  `_selected_prompt_image_ids(..., max_images=)` site at `dialog_service@22bb643:3760` is covered by the
  whole-tree pass). Calls through attribute chains (R4 bases) are bound the same way.
- **R5 resource**: every call `load_prompt(<string literal>)` in a vendored `.py` requires
  `rag/prompts/<literal>.md` to be vendored — exactly the loader's resolution
  (`rag/prompts/template.py:8`: `PROMPT_DIR/<name>.md`, no other extension, no environment
  override). A non-literal argument (`rag/app/resume.py:203` `load_prompt(f"{name}{suffix}")`) is
  recorded in the closure record's `dynamic_prompt_loads` (§4.1), **not** in the manifest's
  `dependencies.dynamic_import_files` (F6: `dependencies()` is unchanged, so the migrated manifest's
  stored block stays equal to the computed one and no re-record or extra recreate follows U4).
  Refusal: `Closure: <f>@<C> loads prompt <name>, not vendored; add --path rag/prompts/<name>.md`. The
  allowlisted `.jinja`/`.jinja2` prompts are rendered through `PROMPT_JINJA_ENV` by other call
  forms and stay outside R5 (a recorded gap; none are vendored today).
- Bindings behind `try/except ImportError` or `if TYPE_CHECKING` count as bindings (existence, not
  behaviour); star imports make the importee's whole binding set (or its literal `__all__`) available.

### 4.1 Introduced violations versus residue (F1)

The base tree already violates R2 in 10 places (§0) and R4/R6 in an unknown number; a check that
refuses the whole tree refuses every update, the RC-135 pair included. Therefore:

- `closure(tree)` is a pure function of a vendor tree returning the **multiset** of R1–R6 violations:
  a map from the key `(rule, importer, importee, name, detail)` to its occurrence count, where `detail`
  carries the reason text only — **no line numbers and no commit ids** in the key (R2-3: line numbers
  would turn every line shift of an updated residue file into "resolved + introduced"; a set would hide
  a second occurrence of a known violation, e.g. `naive.py` gaining the RC-140 import at module scope
  next to the function-local one at `:640`) — plus `dynamic_exporters` (modules that assign
  `globals()[...]` or define a module-level `__getattr__`; names imported from them are never
  violations), `dynamic_prompt_loads` and `unchecked` (R6).
- `plan_update` computes `before = closure(current vendor)` and `after = closure(scratch)`; it
  refuses on every key whose count in `after` exceeds its count in `before` (`introduced`, reported
  with the excess count), with the per-rule messages. `before` is reported as `residue`; a key whose
  count fell is reported as `resolved`. A residue file moved to a new commit with its violation
  unchanged (same key, same count) passes.
- The residue is **not** stored in the manifest (F6) — the manifest stays a byte inventory plus the
  unchanged `dependencies` block. It is pinned as a constant in `test_vendor.py` (`CLOSURE_RESIDUE`,
  like `LAB_CHANGES`): `closure(real vendor) == CLOSURE_RESIDUE` (§7 pin 21a), so any change of the
  residue is a reviewed edit of the pin, and RC-140 stays visible until the fork defines
  `ensure_mistral_ocr_from_env` (or removes the import) and the fix is re-vendored.
- The residue list of U4's first run is written into this design's §0 and into the register entries
  it names (RC-140 today).

### 4.2 The required, recorded lab-image test run (F2, remaining risk)

The closure proves **existence** of every statically named module, name and prompt and the **binding**
of every statically visible module-level call at the mixed commits — not behaviour, not fixtures
resolved by name from `conftest.py`, not JSON data-file schema, not `getattr`/`globals()` access, not
instance-method calls (`obj.method(...)`), not the R6 `unchecked` classes and decorated defs. Those
are caught only by running the vendored tests. So an update is complete only when all three are
recorded in the update's audit entry (the RC's design/acceptance doc and the ledger checkpoint):

1. the `update` output (`updated`, `closure.introduced == []`, `residue`, `unchecked`,
   `tests_required`);
2. the lab-image run of **every** file in `tests_required` with **pytest** (R2-1: 537 of the 538
   vendored test files are pytest-style; `python3 -B -m unittest` collects nothing — probe: `Ran 0
   tests`, exit 5), **named files, never the directory**, from a **writable scratch copy of the vendor
   tree** inside the lab image (the `/sidecar` mount is read-only, `compose.go-app.yml:33,89,133`, and
   `test/unit_test/conftest.py:47` `os.makedirs` under the tree fails there with `Errno 30`). Proven
   recipe (RC-135, 2026-11-12, `test_symbol_lexicon.py`: 68 passed):
   `/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/forktest_inv234.sh`
   — `docker run --rm --network none` on `ragflow-go-lab-app:local`, the worktree's `vision_sidecar`
   mounted read-only at `/sidecar`, `/lab-python`, site-packages, `/lab-assets`, NLTK data and
   `rag/res` read-only, `--tmpfs /tmp:exec`, `cp -r /sidecar/vendor /tmp/v`, an inert
   `RAGFLOW_CONFIG` (mysql host `127.0.0.1:1`, user `denied`), `RAG_PROJECT_BASE=/lab-assets`, then
   `cd /tmp/v && python -B -m pytest -p no:cacheprovider --color=no -q <named files>`. U8 moves that
   script into `vision_sidecar/harness/` (`forktest.sh`, parameterised by sidecar path) so the recipe
   is tracked. The record must state **`collected N > 0` and `N passed, 0 failed, 0 errors`** per
   file, with pytest's output retained under the audit directory; a collection error or `0 collected`
   is a failed step, not a run.
   Files that need services run with `forktest.sh --lab-services` (2026-11-14, review r1 folded; the
   default stays `--network none`). The run creates a MySQL database and user `forktest_<runid>` in
   `ragflow-go-stack-mysql-go-1` (grant on that database only, `_` escaped in the grant), creates the
   fork schema there with `init_database_tables`, and starts a throwaway Qdrant (`forktest_<runid>_qdrant`,
   the image `qdrant-go` uses, tmpfs storage, no published port) on a per-run internal network;
   `DOC_ENGINE=qdrant` names it explicitly, so the configured doc store is never the live `qdrant-go` (a test
   that names `qdrant-go` itself would still reach it). The test container (`--init`, so INT/TERM stop the
   container and pytest with it; named `<runid>_run` and removed first by the cleanup) joins the per-run network and `ragflow-go-lab_qdrant-go-private`
   (for MySQL only; kvrocks, MinIO, NATS, `qdrant-go` and the app containers remain reachable by name
   there, and nothing in the config points at them). MinIO is an unresolvable host with denied
   credentials, Redis is unconfigured with a per-run `RAGFLOW_SECRET_KEY`. An EXIT trap removes only
   what the run created; a failed removal after a green run exits 3. The lab has no Elasticsearch;
   no RC-135 file needs one (the `KeyError: 'hosts'` failures were the `DOC_ENGINE` default, not an ES
   requirement). RC-135 records `vendor_per_file_commit/rc135_forktest_lab_services_*.txt`:
   `test_dialog_service_chat_tail_round3.py` 12/12 passed (10 failed without services);
   `test_structure_rows_excluded_inv229.py` 27 passed, 1 failed; `test_cross_modal_rerank.py` 43 passed,
   1 failed (`docker/jina_runtime/server.py` not vendored); `test_sse_producer_liveness.py` collection
   error. The inv229 failure and the collection error are one fork defect, not the environment:
   `api/apps/restful_apis/evaluation_api.py:25` and `coverage_api.py:28` import `chunk_api` directly,
   and `chunk_api.py:312` uses the `manager` Blueprint that only `register_page` injects, so importing
   `api.apps` raises `NameError: name 'manager' is not defined` whenever the directory lists either
   file before `chunk_api.py` (the tmpfs copy in the run container does; the host checkout's directory
   order does not). The control with the pair
   at `22bb643` (`..._control_base.txt`) shows the same results, so the pair does not change them.
3. one retrieval per test dataset after the recreate, logs scanned for `byte drift|traceback|panic`.

`update` takes the test files at `C` in the same run (they are allowlisted) and lists them in
`tests_required` together with the tests of every importer R3/R4/R6 touched. The tool cannot run the
lab image; it makes the list exact and the omission visible. **Who checks the record** (nothing is
mechanical here): the author of the RC's acceptance entry asserts steps 1–3 with the retained outputs,
and the reviewer of the ledger checkpoint that names the update (`go_migration_execution.md`) verifies
that the `tests_required` list in the `update` output and the files in the pytest output are the same
set and that every one collected. A per-file update whose record lacks step 2 is "not deployed" in the
ledger's sense.

Worked example (RC-134/136, `--path api/db/services/vision_pipeline.py --path
api/db/services/citation_attribution.py --commit 20f1a44f6`): R1 refuses on `evidence_units`
(absent, present at `C`); R2 refuses on `GROUNDER_UNIT_LOCATOR_TEMPLATE` from
`rag/prompts/generator.py@22bb643`; adding `generator.py` at `C` triggers R5 for
`grounder_unit_locator.md` and R1/R2 for whatever `generator.py@C` newly imports; `citation_attribution.py`'s
new names (`canonical_artifact_label`, `extract_artifact_labels`) pass R2 at 22bb643. R6 then refuses
in the reverse direction: `dialog_service.py@22bb643:2004-2010` calls `_prompt_image_ids(...,
max_images=...)` and `vision_pipeline.py@20f1a44f6:5775` has no such parameter;
`dialog_service.py@22bb643:3561-3563` calls `_selected_prompt_image_ids(..., max_images=...)` and
`vision_pipeline.py@20f1a44f6:2575` names it `max_units` — so `dialog_service.py` must move to `C` with
`vision_pipeline.py` (and the AST probe's 11 drifted signatures pull `citation_attribution.py` and
`generator.py` along). The tool
computes the closure in a few refuse-and-add rounds (`audit` lists the `new`/`ahead` candidates); the
operator decides whether that closure (likely most of the inv-231 slice: `evidence_units.py`,
`grounding_fragments.py`, `grounding_waves.py`, `section_evidence.py`, `follow_up.py`,
`dialog_service.py`, `generator.py`, `common/llm_call_kind.py`, four prompts and their tests) is a
per-file update worth doing, or whether RC-134/136 wait for the next whole-tree re-vendor. The design
does not decide that; it makes the closure visible and refuses to vendor less.

## 5. Migration of the existing manifest (one-shot)

Script `docs/develop/audits/vision_critical_path_20261018/vendor_per_file_commit/migrate_format2.py`
(same precedent as `rc128/mutate.py`): reads the format-1 manifest, writes format 2:

1. Inputs (F8): the format-1 manifest, the fork path, and an explicit conversion list
   `{path: commit}` given on the command line (`--convert <path>=<commit>`, repeatable). Every entry
   **not** in the list: `commit = source_head (22bb643…)`; `dirty` removed; `bytes`, `sha256`,
   `lab_change` unchanged; precondition per entry: a plain entry's `sha256`, or a lab change's
   `fork_sha256`, equals `sha256(git show source_head:path)` — true today for all 1318 + 13 (§0).
   Every entry **in** the list: it must carry `lab_change`; preconditions `sha256 ==
   sha256(git show commit:path)`, `lab_change.fork_sha256 == sha256(git show source_head:path)`,
   `commit` descends from `source_head`; result: `{commit, bytes, sha256}` with `lab_change` dropped.
   Any precondition failing → refuse, nothing written, the failing path and both digests named.
2. Base branch: the migration lands on `lab/inv234-revendor` (worktree `ragflow_go-inv234`), on top
   of `bbecac5b5`, with `--convert rag/utils/symbol_lexicon.py=20f1a44f6 --convert
   test/unit_test/rag/utils/test_symbol_lexicon.py=20f1a44f6`, so the two RC-135 entries become
   **plain entries at `20f1a44f6`** (verified: `sha256` equals that blob, `fork_sha256` the base blob).
   The closure code (U4) does not exist yet when the migration lands (§6 order), so the RC-135
   closure is proven by hand in this design (§0: no import delta in either file, importers take only
   names that are still bound, identical binding sets; R6: `get_symbol_lexicon()` takes no arguments
   at either commit and `SymbolLexicon`'s constructor is unchanged — the diff touches `annotate`'s body
   only) and re-proven mechanically by `provenance --source` (U5, lands with the migration) and by the
   first `update` run once U4 lands (the closure pass covers the whole tree). `test_vendor.LAB_CHANGES`
   returns to the 13 entries. If the operator prefers the main branch, the alternative is the same
   migration on `spike/go-qdrant-rc1` with an empty conversion list, followed — once U3/U4 land, and
   only if that branch first takes the stopgap's two lab-change records — by `update --commit
   20f1a44f6 --path rag/utils/symbol_lexicon.py --path test/unit_test/rag/utils/test_symbol_lexicon.py
   --retire-lab-change rag/utils/symbol_lexicon.py --retire-lab-change
   test/unit_test/rag/utils/test_symbol_lexicon.py` (R2-5: the fork blob at `20f1a44f6` differs from
   `fork_sha256`, so §3.1 step 3 demands the retire flag for both). Without the stopgap records on that
   branch, the same `update` without the retire flags vendors the two files as plain new-commit entries
   (§9 Q1).
3. `format = 2`; `source_head` unchanged; `dependencies` unchanged (same bytes). Acceptance of the
   migration commit: `verify`, `provenance --source /home/jo/rf/ragflow_p1` (U5 lands in the same
   commit, F3) and the named test files of §8 all pass on the result.
4. The manifest bytes change → recreate api, ingestor, admin after deploy (§1.3); before that, no
   ingestion task RUNNING (CLAUDE.md rule on the live bind mount).
5. Goldens: `fork_settings_golden.json` and `q1_retrieval_goldens.json` record `source_head`, which
   does not move → no regeneration. P5's drift trigger (`files[rel].sha256`) is unchanged.

## 6. Units

Each unit: one job, input, output, named failure state. Dependencies only where one reads another's
output; U2 and U7 can start in parallel with U1; U3–U6 depend on U1.

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| U1 format + verify | `format 2` shape in `verify` (entry `commit` 40-hex required, `dirty` gone), format-1 refusal, `render_manifest` unchanged | current `vendor_tool.verify`, W6 fixtures | `verify` accepting only format 2; fixtures updated | a format-1 or commit-less manifest → `ValueError("Manifest format …")`; the real manifest is still format 1 at this point, so U1 ships only together with U2 |
| U2 migration script | one-shot format-2 writer with the §5 preconditions and the explicit `--convert` list | format-1 manifest, read-only fork, conversion list | format-2 manifest file + a printed record `{entries, converted, lab_changes, commits}` | any per-entry precondition failing → refuse, nothing written |
| U3 update per file | §3.1 (`--path`, new entries, `--retire-lab-change`, `--all`, `source_head` rule, per-entry ancestry (F7), delete the unlisted sweeps and `--allow-lab-change`) | U1 | `update` as specified, with `tests_required` | every refusal leaves vendor and manifest byte-identical (pinned by `snapshot()` as today) |
| U4 closure | §4 R1–R6 as a pure `closure(root)` + `introduced = after − before` in `plan_update` (§4.1); `CLOSURE_RESIDUE` pin | U1, U3 | refusal messages naming importer/commit/module/name/detail; `residue`, `dynamic_exporters`, `dynamic_prompt_loads` in the output | an introduced violation refuses the update; the residue and the two known `missing_local_imports` stay recorded, not refused |
| U5 provenance | §3.3 host command incl. invariant B per entry | U1 | `{checked, lab_changes, commits}` | entry not the blob of its commit, or commit not a descendant of the base → refuse |
| U6 audit + copy | §3.4 report mode, §3.5 per-commit copy with `--oracle`, delete the `audit == manifest` precondition | U1 | report / reconstructed tree | copy with lab changes and no `--oracle` → refuse |
| U7 harness + goldens | W4 keeps `commit`, drops `dirty`; mutant O3 (W9) re-quoted to the new text; P5 drops the `dirty` read; W6/P3 fixtures gain `commit` | §1 rows W4, W6, W9, P3, P5 | oracle tree with mixed commits verifies; the mutation driver applies O3 | `materialise_oracle` of a format-2 manifest fails `verify` → the q1e harness refuses to run (already its behaviour) |
| U8 docs + pins | README §"Source and reproducibility", rebase prompt `:51-70`, register RC-135 (stopgap superseded) and RC-140 (residue), ledger checkpoint, `test_vendor` pins of §7 | U1–U7 | docs state format 2, `provenance`, closure, the §4.2 record, recreate rule | — |

Order of landing (F3, R2-4): **commit 1 = U1 + U2 + U5 + U7 + the format-2 entry shape in every
writer + the §7 pins of those units** — the manifest is migrated, `verify` accepts only format 2,
the oracle writer, O3 and every fixture emit `commit`, `provenance` is available for the migration's
acceptance, and the two tool writers that still exist in commit 1 already write format 2: `plan_update`
builds `{commit: head, bytes, sha256}` (`vendor_tool.py:252` today) and `audit` returns `format: 2`
with `commit = <commit>` per entry and no `dirty` (`:143-145` today); their whole-tree semantics are
unchanged until commit 2. So no state exists in which a writer produces a manifest `verify` rejects
after the write (R2-4's scenario: an `update` run in the mounted checkout between the commits would
otherwise stop every sidecar worker until the manifest is restored). The tree never carries a
manifest the tool refuses and the q1e oracle harness never breaks between commits. **Commit 2 = U3 +
U4** (per-path update, retire flag, ancestry, closure, with `CLOSURE_RESIDUE` fixed by U4's first run
over the real vendor). **Commit 3 = U6.** **Commit 4 = U8 docs + `harness/forktest.sh`.** Deploy =
recreate api/ingestor/admin once after commit 1 lands in the mounted checkout (no RUNNING ingestion
task first); commits 2–4 change no manifest byte and need no recreate.

## 7. Pins (one per cell; the mutant that must make it fail)

Host run: `python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py -v` (named file).
Each pin is mutation-tested before it counts (break the code, see the pin fail, restore).

| # | Cell | Pin | Mutant |
|---|---|---|---|
| 1 | real manifest shape | every entry has a 40-hex `commit`, no `dirty`, `format == 2`, `source_head` 40-hex | drop `commit` from one entry in a copy → `verify` refuses |
| 2 | format-1 refusal | `verify`/`update`/`provenance`/`copy` on `{"format": 1, …}` → `ValueError("Manifest format")` | remove the format check → pin fails |
| 3 | per-file update | miniature repo, two commits where **both** `rag/a.py` and `rag/b.py` differ at two; `update --commit two --path rag/b.py`: only `rag/b.py` bytes and `commit` change, `rag/a.py` keeps the bytes and `commit == first` (proves the "Unlisted file differs" sweep is gone), `source_head == first`; naming every file per path still leaves `source_head == first` | make `update` set `source_head = C` / re-add the unlisted sweep → pin fails |
| 4 | whole-tree update | `update --commit two --all` → every `commit == two`, `source_head == two`; a vendored file absent at two → `missing from commit`, nothing written | keep `source_head` → pin fails |
| 5 | new entry | `update --path test/unit_test/rag/test_new.py` (absent from the manifest, present at two) → entry added with `commit == two` | re-add the "Unlisted new file" refusal → pin fails |
| 6a | lab change, fork moved | entry `rag/b.py` with `lab_change` whose `fork_sha256` is the blob at one; `rag/b.py` changed at two; `update --commit two --path rag/b.py` refuses with the path and register; vendor + manifest byte-identical; `--retire-lab-change rag/b.py` replaces by the fork blob at two, no `lab_change`, `commit == two`; `--retire-lab-change rag/b.py` without `--path rag/b.py` is an error | drop the refusal / drop the retire branch |
| 6b | lab change, fork unchanged | same entry, `rag/b.py` untouched at two (another file moved); `update --commit two --path rag/b.py` and `--all` keep the lab bytes and `lab_change`, set `commit == two`; `--retire-lab-change rag/b.py` → `nothing to retire`, nothing written | bump `commit` without comparing the digest (then 6a's refusal fires here) / drop the `nothing to retire` check |
| 7a | descendant rule, base | `update --commit <first>` while `source_head == second` (or an unrelated branch commit) → `not a descendant` | drop the `merge-base` check |
| 7b | descendant rule, entry (F7) | `rag/b.py` at two, `source_head == first`, a sibling commit `two-b` branched from first: `update --commit two-b --path rag/b.py` and `--all` → `backward or sideways move` naming `rag/b.py` and two, nothing written; `--commit two --path rag/b.py` (same commit) → `unchanged`, nothing written | check only `source_head` ancestry |
| 8 | closure R1 | `rag/b.py@two` imports `rag.c` (new at two, not named) → `Closure: … add --path rag/c.py`; adding `--path rag/c.py` passes | let R1 record instead of refuse |
| 9 | closure R2 forward | `rag/b.py@two` does `from rag.a import NEW` while `rag/a.py` stays at one → refuse naming `rag/a.py@one`; `NEW` only in a literal `__all__` of `rag/a.py` → **still refused** (F4); `NEW` bound inside a top-level `try:` body → pass; submodule `from rag import sub` where `rag/sub.py` vendored → pass; relative `from . import a` and a function-local `from rag.a import NEW` are checked the same way | skip the name set / count `__all__` as a binding / skip function bodies |
| 10 | closure R3 reverse | `rag/a.py@one` imports `GONE` from `rag.b`, `rag/b.py@two` dropped it → refuse naming `rag/a.py@one` and `rag/b.py@two` | skip the reverse pass |
| 11a | closure R4 attribute | `rag/b.py@two`: `from rag import a; a.NEW()` → refuse; rebound `a = …` before use → pass | skip attribute reads |
| 11b | closure R4 dotted chain (F5) | `rag/b.py@two`: `import rag.sub.c` then `rag.sub.c.NEW()` with `rag/sub/c.py` at one lacking `NEW` → refuse naming `rag/sub/c.py@one`; `rag.sub.c.OLD()` → pass | resolve only the first segment |
| 11c | closure R6 call shape (F2) | `rag/a.py@one` calls `f(x, max_images=3)`; `rag/b.py@two` defines `def f(chunks, max_units=3)` → refuse naming `rag/a.py@one`, `rag/b.py@two`, `max_images`; `def f(chunks, **kw)` → pass; `f(*args)` with a new required parameter → pass (unpacking checks names only); updated importer calling an unchanged importee with one positional too many → refuse; `f` rebound at top level → not checked | skip keyword names / skip positional count / skip the reverse direction |
| 11d | R6 binding rules (R2-2) | `def f(x)` + `f(1, x=2)` → refuse (`x bound twice`); `def f(x, /)` + `f(x=1)` → refuse (positional-only); `def f(*, k)` + `f(1)` → refuse (keyword-only filled positionally); `def f(a, *, k=1)` + `f(1, k=2)` → pass; `def f(x)` + `def g(f): f(1, 2)` (parameter shadows the import) → not checked | accept keyword for positional-only / allow duplicate binding / ignore scope shadowing |
| 11e | R6 callable resolution (R2-2) | `class C:` with `def __init__(self, a)` + `C(1)` → pass, `C(1, 2)` → refuse (receiver dropped); `@dataclass class D: a: int` + `D(1)` and `D(1, 2, 3)` → both **unchecked**, listed in the output, never refused; same for a `NamedTuple`, a `BaseModel`, a class with no `__init__` inheriting one, an `Exception` subclass; `@overload def f(x: int)…; @overload def f(x: str)…; def f(x, y=0)` + `f(1, 2)` → pass against the final def; `@some_wrapper def f(x)` + `f(1, 2)` → unchecked; `g = functools.partial(f, 1)` + `g(2)` → not checked | bind against the overload stub / refuse a dataclass construction / check a decorated def |
| 12 | closure R5 prompt | `rag/b.py@two` calls `load_prompt("x")` with `rag/prompts/x.md` only at two → refuse; naming the prompt → pass; `load_prompt(var)` → listed in the output's `closure.dynamic_prompt_loads`, **not** in `manifest.dependencies.dynamic_import_files` (F6: the stored `dependencies` block equals the recomputed one after the update), no refusal | skip the literal scan / write it into `dependencies` |
| 13 | verify offline | `verify` of a format-2 manifest with an unreachable `commit` (no git) passes; a wrong `sha256` still refuses | make `verify` call git → pin (no `git` on PATH in the subprocess) fails |
| 14 | provenance | `provenance --source`: passes on the fixture; an entry whose `sha256` is not its `commit`'s blob refuses naming the file and both digests; a lab change checks `fork_sha256`, not `sha256`; an entry whose `commit` is a sibling of `source_head` → refuse (invariant B) | compare `sha256` for lab changes / drop the ancestry check |
| 15 | copy mixed | after pin 3, `copy` into a fresh root reconstructs `rag/a.py` from one and `rag/b.py` from two, `verify` passes; with a lab change: refuse without `--oracle`, oracle tree without `lab_change` with it | ignore `entry.commit` and use `source_head` |
| 16 | audit report | `audit --commit two --manifest m` reports `rag/b.py: ahead`, `test_new.py: new`, a removed file `removed`, a lab-changed file `lab_changed (unported)` | mislabel one class |
| 17a | migration, default | `migrate_format2.py` on a format-1 fixture → every `commit == source_head`, no `dirty`, `lab_change` kept; a fixture digest not matching the base blob → refuse, nothing written | skip the precondition |
| 17b | migration, conversion (F8) | `--convert rag/b.py=two` on a lab-changed entry whose `sha256` is the blob at two and `fork_sha256` the blob at one → plain entry `{commit: two}`; refusals, each with nothing written: the entry has no `lab_change`; `sha256` is not the blob at two; `fork_sha256` is not the base blob; two does not descend from the base; `--convert rag/nope.py=two` (path not in the manifest); `--convert rag/b.py=two --convert rag/b.py=one` (duplicated path) | skip any one of the six preconditions |
| 18 | LAB_CHANGES | real manifest: `lab_change` set == the 13 (RC-49/119/128); RC-135 entries are plain with `commit == 20f1a44f6…` | — (data pin; fails if the stopgap records survive) |
| 19 | oracle mixed | `test_q1e3_prodbug.make_repo` format 2 with mixed commits: `materialise_oracle` keeps `commit`, no `dirty`, `verify` passes, no `lab_change` | drop `commit` in W4 |
| 20 | retired by update, not by record | `record_lab_changes` leaves `commit` untouched and still keeps the first `fork_sha256` on a second record | overwrite `commit` in W3 |
| 21a | real-tree residue (F1) | `closure(real vendor)` == `CLOSURE_RESIDUE` (the §0 list as fixed by U4's first run, RC-140's two sites included, as key→count); `dynamic_exporters` contains `agent/component/__init__.py`; an update that introduces no violation while the residue exists → not refused; an update that introduces one → refused naming only the introduced one | refuse on `after` instead of the count comparison / drop the `globals()` exporter rule |
| 21b | residue multiset (R2-3) | miniature residue: `rag/a.py@one` has a function-local `from rag.gone import G` (key count 1); `rag/a.py@two` adds the same import at module scope → count 2 → refused naming the key and the excess; `rag/a.py@two` keeps exactly one such import but at another line, plus unrelated edits → count 1 → not refused, reported in `residue` | put line numbers in the key / compare as a set |
| 22 | tests_required | after pin 3, the output's `tests_required` lists `test/unit_test/rag/test_b.py` (importer of `rag.b`) and the updated test file; after pin 11c's importer refusal is resolved by moving `rag/a.py`, its test is listed too; the listed files are pytest-collectable (`pytest --collect-only -q` on the fixture collects > 0 for each) | drop the importer tests / list a non-test module |
| 23 | mutation driver O3 | `q1e3_prodbug_mutation_check.py` applies O3 to the new oracle-writer text and the named test fails under it | — (driver check; fails if the quote is stale) |

## 8. Verification commands and size

Host (named files only): `python3 -B vision_sidecar/vendor_tool.py verify`;
`python3 -B vision_sidecar/vendor_tool.py provenance --source /home/jo/rf/ragflow_p1`;
`python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py -v`;
`python3 -B -m unittest discover -s vision_sidecar -p test_q1e3_prodbug.py -v`;
`python3 -B vision_sidecar/lab_imports.py`; `pyright --project vision_sidecar/pyrightconfig.lab.json`;
`python3 -B vision_sidecar/harness/q1e3_prodbug_mutation_check.py` (names `vendor_tool.py`).
Go (unchanged readers, regression only): `bash build.sh --test ./internal/ingestion/forkrun/...
./internal/forkquery/route/...` (T1, T2 read the real manifest through G6).
Lab: after the manifest lands in the mounted checkout, recreate api/ingestor/admin (no RUNNING
ingestion task first), one retrieval per test dataset, logs scanned for `byte drift|traceback|panic`;
a canonical result must carry the new `manifest_sha256` (otherwise G7 refuses every result).

Size (v1.1): `vendor_tool.py` about +260/−60 lines (closure R1–R6 + residue ~160, provenance ~30,
update/audit/copy ~70); `test_vendor.py` about +280 (23 pin rows); migration script ~80;
`q1e_prodbug.py`/`q1e3_prodbug_mutation_check.py`/`gen_fork_settings_golden.py`/`test_q1e3_prodbug.py`
~25 together; docs ~80 lines. Two review rounds at most (`TIER: complex` for the tool diff: a guard
that can refuse every update, with the writer list of §1.1 in the brief and §4.1/§4.2 as the
binding list).

## 9. Open operator questions

- **Q1 base branch of the migration**: on `lab/inv234-revendor` (RC-135 entries migrate to plain
  entries at `20f1a44f6`, recommended: no second re-vendor step), or on `spike/go-qdrant-rc1` with
  the two files then updated by `update --path`? Either way the stopgap commit `bbecac5b5` is
  superseded and the register's RC-135 entry says so.
- **Q2 keep `copy`?** The vendor tree is tracked in the lab repo; reconstruction is a git checkout
  plus `provenance --source`. `copy` survives only as the oracle builder, which `materialise_oracle`
  already is. Recommendation: delete `copy` (AGENTS.md: one path), keep `audit` as the report.
- **Q3 RC-134/136 scope**: take the inv-231 closure as a per-file update now (the tool will name it
  exactly), or wait for the next whole-tree re-vendor? Not a tool question; the tool refuses to
  vendor less than the closure either way.
- **Q4 file removal** via `update` (a fork file deleted at `C`): out of scope here; an explicit
  `--remove <path>` with its own reverse-closure pass is a later unit if needed.

## 10. Hard facts of the brief that are wrong or imprecise

- UNIT: brief hard-facts / VERDICT: wrong path / REASON: "generator.py" in the inv-231 closure is
  `rag/prompts/generator.py`; `api/db/services/generator.py` never existed in the fork /
  EVIDENCE: `git log -1 20f1a44f6 -- api/db/services/generator.py` empty; `git show
  20f1a44f6:rag/prompts/generator.py:955` defines `GROUNDER_UNIT_LOCATOR_TEMPLATE` / SCOPE: brief only.
- UNIT: brief hard-facts / VERDICT: imprecise / REASON: "the 2 RC-135 entries" exist only on
  `lab/inv234-revendor` (`bbecac5b5`, 15 `LAB_CHANGES`); the manifest on `spike/go-qdrant-rc1` has 13 /
  EVIDENCE: `git show bbecac5b5 -- vision_sidecar/test_vendor.py` / SCOPE: §5 step 2, Q1.
- UNIT: brief hard-facts / VERDICT: correct, sharpened / REASON: the README section on the
  commands is "Source and reproducibility" at `README.md:228-280` (there is no heading "Offline
  boundary checks"; that phrase names the command list at `:254-260`) / EVIDENCE: `grep -n '^## '
  vision_sidecar/README.md` / SCOPE: U8.
- Everything else in the brief's hard-facts block (tool line numbers, manifest keys, 13 lab changes,
  oracle restore by `fork_sha256`, rebase-prompt span) was re-verified and holds.

## 11. Binding on the code review of U4/U6 (round cap reached; operator: fold, no third round)

The reviewer of the U3/U4 diff (`TIER: complex`) and of the U6 diff (`TIER: regular`) verifies each
item against the code, with the pin named:

1. R6 binds calls by Python's rules (positional-only, keyword-only, duplicate binding, receiver
   dropped, final non-overload def) and records dataclass/NamedTuple/BaseModel/inherited/exception
   constructors and decorated defs as `unchecked`, never refused — pins 11c–11e (R2-2).
2. The closure residue is compared as a multiset of `(rule, importer, importee, name, detail)` counts
   with no line numbers or commit ids in the key — pins 21a/21b (R2-3).
3. `update` prints `tests_required` with every importer R3/R4/R6 touched, and each listed file collects
   under pytest — pin 22; `harness/forktest.sh` is the tracked runner (R2-1).
4. Commit 1 contains the format-2 entry shape in `plan_update` and `audit` (`commit` per entry, no
   `dirty`, `format: 2`) — pin 1 plus `UpdateTests.setUp`'s `audit` fixture (R2-4).
5. `--convert` refuses a path not in the manifest and a duplicated path — pin 17b.
6. `--retire-lab-change` is demanded exactly when the fork blob at `C` differs from `fork_sha256` —
   pins 6a/6b (R2-5's scenario).
7. The §4.2 record of the first real per-file update (RC-135 on the chosen branch, or RC-134/136)
   names pytest, the scratch copy, `collected N > 0`, all passed, and both checkers.
