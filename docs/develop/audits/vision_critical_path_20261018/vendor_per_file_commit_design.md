# Vendor manifest: a fork commit per file — design v1

Date 2026-11-12. Designer: Claude (Fable 5.1). Status: DESIGN, not implemented; no code, container or
config was changed. Operator ruling 2026-11-12: "proceed with the cleaner design".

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
- Manifest readers at runtime hold the whole-manifest digest for the process lifetime (§1, Go rows);
  Python producers recompute it per worker process. `validate.go:201` refuses a result whose
  `provenance` (`fork_commit`, `manifest_sha256`) differs from what Go loaded at start.

## 1. Enumeration — every reader and writer of the manifest and of `source_head` / `fork_sha256` / `lab_change`

Method: `grep -rn` over `*.py *.go *.md *.yml` (RTK-filtered output re-run with `rtk proxy grep`),
CodeGraph `explore` (the MCP tool, not the CLI; same index) for `LoadFactoryCatalog`, `Provenance`,
`ProcessSidecar`, which returned every Go caller with source; Serena `find_referencing_symbols` was
not run: no Go reader passes the manifest through a callback or method value (every reader is a
direct `os.ReadFile` + `json.Unmarshal` at process start, confirmed by the `rtk proxy grep` sweep of
`manifest.json` over `internal/`), so there was no site CodeGraph could have missed. The implementer
re-runs the CodeGraph CLI (`codegraph callers LoadFactoryCatalog`) at the start of U1 as the rule
requires.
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
   `Commit <C> is not a descendant of the base <source_head>`.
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
`{source_head, updated, new, retired, missing_local_imports, closure: ok}`.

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

Rule (checked on the scratch tree in `plan_update` step 5, over the whole tree, both directions):

- **R1 module**: every static local import (`import a.b`, `from a.b import x`, relative forms
  resolved as today) of every vendored `.py` names a vendored module or package — as today, with one
  change: a module that is **absent from the vendor but present at `C`** is refused, not recorded:
  `Closure: <f>@<C> imports <a.b>, present in the fork at <C> but not vendored; add --path <a/b.py>`.
  A module absent from both stays a recorded `missing_local_imports` gap (the two known ones).
- **R2 name, forward**: for `from a.b import x` where `a.b` is a vendored module: `x` is a
  top-level binding of `a.b`'s vendored AST (FunctionDef/AsyncFunctionDef/ClassDef, Assign/AnnAssign
  targets, `Import`/`ImportFrom` aliases, names listed in a literal `__all__`) or a submodule file
  `a/b/x.py` / `a/b/x/__init__.py`. Refusal: `Closure: <f>@<cf> imports <x> from <a.b>, which the
  vendored <a/b.py>@<cb> does not define`.
- **R3 name, reverse**: the same rule applied to every importer `g` of an updated file: a name `g`
  imports from `f` must still be bound in `f`'s new AST. Refusal: `Closure: vendored <g>@<cg>
  imports <x> from <f>, which <f>@<C> no longer defines`.
- **R4 attribute**: for `import a.b as m` / `from a import b` where `b` is a module, every
  `m.<attr>` / `b.<attr>` attribute read in that file whose base `Name` is bound by that import and
  never rebound at top level is checked against the module's top-level bindings. Refusal text as R2.
- **R5 resource**: every call `load_prompt(<string literal>)` in a vendored `.py` requires
  `rag/prompts/<literal>.md` to be vendored — exactly the loader's resolution
  (`rag/prompts/template.py:8`: `PROMPT_DIR/<name>.md`, no other extension, no environment
  override); a non-literal argument lands in `dynamic_import_files` (already recorded). Refusal:
  `Closure: <f>@<C> loads prompt <name>, not vendored; add --path rag/prompts/<name>.md`. The
  allowlisted `.jinja`/`.jinja2` prompts are rendered through `PROMPT_JINJA_ENV` by other call
  forms and stay outside R5 (a recorded gap, same class as dynamic imports).
- Bindings behind `try/except ImportError` or `if TYPE_CHECKING` count as bindings (existence, not
  behaviour); star imports make the importee's whole binding set available.

Scope statement (in the tool's output and the README): the closure proves **existence** of every
statically named module, name and prompt at the mixed commits, not behaviour. Behaviour at mixed
commits is proven by running, in the lab image, the vendored unit tests of every updated file and of
every importer the reverse pass touched (named files, never the directory). `update` therefore takes
the test files at `C` in the same run (they are allowlisted); the acceptance of each RC names them.

Worked example (RC-134/136, `--path api/db/services/vision_pipeline.py --path
api/db/services/citation_attribution.py --commit 20f1a44f6`): R1 refuses on `evidence_units`
(absent, present at `C`); R2 refuses on `GROUNDER_UNIT_LOCATOR_TEMPLATE` from
`rag/prompts/generator.py@22bb643`; adding `generator.py` at `C` triggers R5 for
`grounder_unit_locator.md` and R1/R2 for whatever `generator.py@C` newly imports; `citation_attribution.py`'s
new names (`canonical_artifact_label`, `extract_artifact_labels`) pass R2 at 22bb643. The tool
computes the closure in a few refuse-and-add rounds (`audit` lists the `new`/`ahead` candidates); the
operator decides whether that closure (likely most of the inv-231 slice: `evidence_units.py`,
`grounding_fragments.py`, `grounding_waves.py`, `section_evidence.py`, `follow_up.py`,
`dialog_service.py`, `generator.py`, `common/llm_call_kind.py`, four prompts and their tests) is a
per-file update worth doing, or whether RC-134/136 wait for the next whole-tree re-vendor. The design
does not decide that; it makes the closure visible and refuses to vendor less.

## 5. Migration of the existing manifest (one-shot)

Script `docs/develop/audits/vision_critical_path_20261018/vendor_per_file_commit/migrate_format2.py`
(same precedent as `rc128/mutate.py`): reads the format-1 manifest, writes format 2:

1. Every entry: `commit = source_head (22bb643…)`; `dirty` removed; `bytes`, `sha256`, `lab_change`
   unchanged. Precondition checked by the script against `ragflow_p1` (read-only `git show`): every
   plain entry's `sha256`, and every lab change's `fork_sha256`, equals the `22bb643` blob — true
   today for all 1318 + 13 (§0).
2. Base branch: the migration lands on `lab/inv234-revendor` (worktree `ragflow_go-inv234`), on top
   of `bbecac5b5`, so the two RC-135 entries are migrated as **plain entries at `20f1a44f6`**
   (`lab_change` dropped, `commit = 20f1a44f6…`, `sha256` unchanged — verified equal to that blob).
   The closure code (U4) does not exist yet when the migration lands (§6 order), so the RC-135
   closure is proven by hand in this design (§0: no import delta in either file, importers take only
   names that are still bound, identical binding sets) and re-proven mechanically by
   `provenance --source` and by the first `update` run once U4 lands (the closure pass covers the
   whole tree, not only the named paths). `test_vendor.LAB_CHANGES` returns to the 13 entries.
   If the operator prefers the main branch, the alternative is the same migration on
   `spike/go-qdrant-rc1` followed by `update --commit 20f1a44f6 --path rag/utils/symbol_lexicon.py
   --path test/unit_test/rag/utils/test_symbol_lexicon.py` (§9 Q1).
3. `format = 2`; `source_head` unchanged; `dependencies` unchanged (same bytes). `verify` and
   `provenance --source /home/jo/rf/ragflow_p1` must both pass on the result.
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
| U2 migration script | one-shot format-2 writer with the §5 precondition | format-1 manifest, read-only fork | format-2 manifest file + a printed record `{entries, lab_changes, commits}` | any entry whose digest is not the `22bb643` blob → refuse, nothing written |
| U3 update per file | §3.1 (`--path`, new entries, `--retire-lab-change`, `--all`, `source_head` rule, delete the unlisted sweeps and `--allow-lab-change`) | U1 | `update` as specified | every refusal leaves vendor and manifest byte-identical (pinned by `snapshot()` as today) |
| U4 closure | §4 R1–R5 as `closure(root, names, commits)` called from `plan_update`; reverse pass over importers | U1, U3 | refusal messages naming importer/commit/module/name/importee commit | a closure violation refuses the update; the two known `missing_local_imports` stay recorded, not refused |
| U5 provenance | §3.3 host command | U1 | `{checked, lab_changes, commits}` | entry not the blob of its commit, or commit not a descendant of the base → refuse |
| U6 audit + copy | §3.4 report mode, §3.5 per-commit copy with `--oracle`, delete the `audit == manifest` precondition | U1 | report / reconstructed tree | copy with lab changes and no `--oracle` → refuse |
| U7 harness + goldens | W4 keeps `commit`, drops `dirty`; P5 drops the `dirty` read; P3 fixtures gain `commit` | §1 rows W4, P3, P5 | oracle tree with mixed commits verifies | `materialise_oracle` of a format-2 manifest fails `verify` → the q1e harness refuses to run (already its behaviour) |
| U8 docs + pins | README §"Source and reproducibility", rebase prompt `:51-70`, register RC-135 (stopgap superseded), ledger checkpoint, `test_vendor` pins of §7 | U1–U7 | docs state format 2, `provenance`, closure, recreate rule | — |

Order of landing: U1+U2+U8(pins) in one commit (manifest migrated in the same commit, so the tree
never carries a format the tool refuses), then U3+U4, then U5+U6+U7, then U8 docs. Deploy = recreate
api/ingestor/admin once after the first commit lands in the mounted checkout.

## 7. Pins (one per cell; the mutant that must make it fail)

Host run: `python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py -v` (named file).
Each pin is mutation-tested before it counts (break the code, see the pin fail, restore).

| # | Cell | Pin | Mutant |
|---|---|---|---|
| 1 | real manifest shape | every entry has a 40-hex `commit`, no `dirty`, `format == 2`, `source_head` 40-hex | drop `commit` from one entry in a copy → `verify` refuses |
| 2 | format-1 refusal | `verify`/`update`/`provenance`/`copy` on `{"format": 1, …}` → `ValueError("Manifest format")` | remove the format check → pin fails |
| 3 | per-file update | miniature repo, two commits; `update --commit two --path rag/b.py`: only `rag/b.py` bytes and `commit` change, `rag/a.py.commit == first`, `source_head == first`; naming every file per path still leaves `source_head == first` | make `update` set `source_head = C` → pin fails |
| 4 | whole-tree update | `update --commit two --all` → every `commit == two`, `source_head == two`; a vendored file absent at two → `missing from commit`, nothing written | keep `source_head` → pin fails |
| 5 | new entry | `update --path test/unit_test/rag/test_new.py` (absent from the manifest, present at two) → entry added with `commit == two` | re-add the "Unlisted new file" refusal → pin fails |
| 6a | lab change, fork moved | entry `rag/b.py` with `lab_change` whose `fork_sha256` is the blob at one; `rag/b.py` changed at two; `update --commit two --path rag/b.py` refuses with the path and register; vendor + manifest byte-identical; `--retire-lab-change rag/b.py` replaces by the fork blob at two, no `lab_change`, `commit == two`; `--retire-lab-change rag/b.py` without `--path rag/b.py` is an error | drop the refusal / drop the retire branch |
| 6b | lab change, fork unchanged | same entry, `rag/b.py` untouched at two (another file moved); `update --commit two --path rag/b.py` and `--all` keep the lab bytes and `lab_change`, set `commit == two`; `--retire-lab-change rag/b.py` → `nothing to retire`, nothing written | bump `commit` without comparing the digest (then 6a's refusal fires here) / drop the `nothing to retire` check |
| 7 | descendant rule | `update --commit <first>` while `source_head == second` (or an unrelated branch commit) → `not a descendant` | drop the `merge-base` check |
| 8 | closure R1 | `rag/b.py@two` imports `rag.c` (new at two, not named) → `Closure: … add --path rag/c.py`; adding `--path rag/c.py` passes | let R1 record instead of refuse |
| 9 | closure R2 forward | `rag/b.py@two` does `from rag.a import NEW` while `rag/a.py` stays at one → refuse naming `rag/a.py@one`; same with `NEW` only in `__all__` → pass; submodule `from rag import sub` where `rag/sub.py` vendored → pass | skip the name set / skip `__all__` |
| 10 | closure R3 reverse | `rag/a.py@one` imports `GONE` from `rag.b`, `rag/b.py@two` dropped it → refuse naming `rag/a.py@one` and `rag/b.py@two` | skip the reverse pass |
| 11 | closure R4 attribute | `rag/b.py@two`: `from rag import a; a.NEW()` → refuse; rebound `a = …` before use → pass | skip attribute reads |
| 12 | closure R5 prompt | `rag/b.py@two` calls `load_prompt("x")` with `rag/prompts/x.md` only at two → refuse; naming the prompt → pass; `load_prompt(var)` → recorded in `dynamic_import_files`, no refusal | skip the literal scan |
| 13 | verify offline | `verify` of a format-2 manifest with an unreachable `commit` (no git) passes; a wrong `sha256` still refuses | make `verify` call git → pin (no `git` on PATH in the subprocess) fails |
| 14 | provenance | `provenance --source`: passes on the fixture; an entry whose `sha256` is not its `commit`'s blob refuses naming the file and both digests; a lab change checks `fork_sha256`, not `sha256` | compare `sha256` for lab changes |
| 15 | copy mixed | after pin 3, `copy` into a fresh root reconstructs `rag/a.py` from one and `rag/b.py` from two, `verify` passes; with a lab change: refuse without `--oracle`, oracle tree without `lab_change` with it | ignore `entry.commit` and use `source_head` |
| 16 | audit report | `audit --commit two --manifest m` reports `rag/b.py: ahead`, `test_new.py: new`, a removed file `removed`, a lab-changed file `lab_changed (unported)` | mislabel one class |
| 17 | migration | `migrate_format2.py` on a format-1 fixture → every `commit == source_head`, no `dirty`, `lab_change` kept; a fixture digest not matching the blob → refuse, nothing written | skip the precondition |
| 18 | LAB_CHANGES | real manifest: `lab_change` set == the 13 (RC-49/119/128); RC-135 entries are plain with `commit == 20f1a44f6…` | — (data pin; fails if the stopgap records survive) |
| 19 | oracle mixed | `test_q1e3_prodbug.make_repo` format 2 with mixed commits: `materialise_oracle` keeps `commit`, no `dirty`, `verify` passes, no `lab_change` | drop `commit` in W4 |
| 20 | retired by update, not by record | `record_lab_changes` leaves `commit` untouched and still keeps the first `fork_sha256` on a second record | overwrite `commit` in W3 |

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

Size: `vendor_tool.py` about +180/−60 lines (closure ~90, provenance ~30, update/audit/copy ~60);
`test_vendor.py` about +200; migration script ~60; `q1e_prodbug.py`/`gen_fork_settings_golden.py`
/`test_q1e3_prodbug.py` ~15 together; docs ~60 lines. Two review rounds at most (`TIER: complex`
for the tool diff: a guard that can refuse every update, with the writer list of §1.1 in the brief).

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
