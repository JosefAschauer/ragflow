# RC-214 design review (plan, read-only)

Reviewer: codex gpt-6.1-sol (profile: default). Every finding below was re-checked locally, and a local dry run
was added.
Scope: docs/develop/audits/rc214_vendor_test_data_20261119/design.md. Not run: the real updates, forktest
before/after, the sidecar lab suite, the deploy. Only a scratch dry run and predicate probes ran.

## Impact checked

- `codegraph callers safe_name`: regular (vendor_tool.py:52), commit_tree (:104), plan_update (:960),
  test_vendor.py test_path_allowlist (:328, 332, 335).
- `codegraph callers commit_tree`: provenance (:279), plan_update (:947), audit_report (:219), audit (:198).
- `codegraph callers activate` (lab_imports.py:36, verify at :38): canonical_bootstrap load_query/index/plan
  modules (:541, :596, :631), canonical_answer load_answer_modules (:262), load_chunk_service and others. Every
  canonical loader verifies.
- Readers of the recorded closure:
  - verify (:253-255) compares the whole `dependencies` dict;
  - plan_update (:1000-1004);
  - Closure.__init__ (:580-584) reads `.py` only.
  - No consumer gates `external_import_roots`.
- Vendor root at sys.path[0] (lab_imports.py:55). VendorFinder protects ROOTS + test + scripts only.
- Real-manifest pins the change reaches:
  - test_per_file_commits_are_exactly_the_recorded_ones (test_vendor.py:218-227);
  - test_real_manifest_bytes_and_origins (:36-43);
  - CLOSURE_RESIDUE.
  - No hardcoded manifest digest: the current sha256 is not found in internal/, cmd/, docker/ or vision_sidecar/
    outside vendor; manifest_sha256 is always computed.

## Dry run (scratch copy; nothing written to the repo or the fork)

safe_name was widened in-process exactly as the design says. plan_update then ran at 22bb64331 (6 paths) and at
488e7379c (the golden), on a copy of vision_sidecar/vendor:
- Both updates were accepted. Closure `introduced` was [] both times, missing_local_imports stayed unchanged (2),
  and tests_required was [].
- external_import_roots gains `fastapi` and `uvicorn` (from server.py). No new dynamic_import_files.
- verify passes on the result.
- provenance passes for server.py at base, the golden at 488e7379c, and one fixture at base.
- Codex's independent in-memory overlay gave the same result: 0 introduced, provenance passes for all 7.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium | design.md:55-61 | Two wrong rules pass every proposed pin | Add 4 negatives + 2 mutants | VERIFIED |
| F2 | Low | design.md:40-45; vendor_tool.py:37-38 | No pin covers a FORBIDDEN part inside an admitted JSON path | 1 negative + 1 mutant | VERIFIED |
| F3 | Low | design.md:55 | Positive JSON pins cover only the api and rag roots | Loop the positive pin over TEST_ROOTS | VERIFIED |
| F4 | Low | design.md:80 | Deploy checks verify in the api only | Check all three containers | VERIFIED |

F1
- UNIT: design step 3, pins and mutation list.
- VERDICT: incomplete.
- REASON: two wrong rules pass every proposed pin:
  - (A) a broad `startswith("test/unit_test/")` instead of the TEST_ROOTS entries;
  - (B) `startswith("test/fixtures")` without the `/` boundary.
- EVIDENCE: a local probe of the design's exact pin lists: "A broad unit_test/ passes design pins | unlisted:
  True" and "B no slash passes design pins | fixtures_x: True". Codex's probe agrees.
- SCOPE:
  - negatives `test/unit_test/a.json`, `test/unit_test/unlisted/a.json`, `test/fixtures_x/a.json` and
    `test/benchmark/eval_floors.json` (the real fork shape that `--all` must keep out);
  - mutants A and B.

F2
- UNIT: design step 1/3, FORBIDDEN interplay.
- VERDICT: incomplete.
- REASON: the design does not place the JSON rule after the FORBIDDEN check, and no pin covers a forbidden part
  inside an admitted JSON path.
- EVIDENCE: vendor_tool.py:37-38 (FORBIDDEN precedes EXACT and the suffix rules); design.md:40-45 is silent on
  placement.
- SCOPE: negative `test/fixtures/secrets/a.json`, and a mutant that moves the rule above the FORBIDDEN check.

F3
- UNIT: positive JSON pins.
- VERDICT: incomplete.
- REASON: only `api` (the golden) and `rag` are exercised. A rule that hard-codes a subset of TEST_ROOTS survives.
- EVIDENCE: design.md:55; TEST_ROOTS at vendor_tool.py:18 has 8 entries.
- SCOPE: loop `<root>/x.json` over TEST_ROOTS in test_path_allowlist.

F4
- UNIT: deploy verification.
- VERDICT: incomplete.
- REASON: the design checks verify in the api only. Every canonical loader runs activate -> verify, and the
  ingestor caches the manifest digest.
- EVIDENCE: lab_imports.py:38; codegraph callers activate (above); design.md:80.
- SCOPE: one line in Verification: confirm verify and worker start in api, ingestor and admin.

## Verified clean

- Q1:
  - At 22bb64331, 488e7379c and fork HEAD, the rule admits exactly the 2 fixtures and the golden.
  - Every other JSON under test/ is under test/benchmark/.
  - EXACT admits the 4 `.py` by exact name.
  - The 3 JSONs contain no credentials or host paths.
- Q2:
  - Both `--path` runs pass plan_update:944-945 and provenance:277: the base run has head == base, and 488e7379c
    descends from the base.
  - All 7 entries are new, so no backward-move check applies.
  - The three server.py readers are base entries.
  - No 488e7379c entry reads any of the 7 files.
- Q3: no closure violation is introduced (dry run). verify's equality holds because update records the recomputed
  dict.
- forktest.sh copies the whole vendor (`cp -r /sidecar/vendor /tmp/v`, :125) and runs from /tmp/v (:132).
  `docker/...` and the `scripts/...` paths resolved from the working directory both resolve.
- `git check-ignore` reports none of the 7 vendor paths as ignored (exit 1).
- The new top-level `docker/` (sys.path[0], not protected) shadows nothing: there is no `import docker` in vendor/
  or the sidecar.

## Tests touched (by the design)

test_vendor.py: test_path_allowlist and PER_FILE_COMMITS (golden at RC144_COMMIT). The six base files are covered
indirectly by test_per_file_commits_are_exactly_the_recorded_ones, CLOSURE_RESIDUE (unchanged per the dry run)
and test_real_manifest_bytes_and_origins (missing_local_imports stays 2).

## Verdict

SHIP WITH FIXES: F1 is required; F2-F4 are cheap additions to the same commit.
