# U3 end, unit A4: RV-4 (b) and the two validator tests, sidecar-backed (2026-12-09, lead)

Plan: `u3_end_plan.md` rev 3, row A4. Logs: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/a4/`.

## Result: PASS (gate row 7 closed on tree `90b235854`; B7 carries it to the frozen tree)

- **Binary:** `wp17run.sh test -tags cgo,static,integration -c -o /build/tmp/doc_it.test ./internal/service/document`,
  rc 0 (`compile.log`), on worktree tree `90b2358544c7` (`tree_at_compile.txt`; index == worktree).
- **Real tree** (`real2.log`, rc 0): all three PASS for the first time on any tree:
  - `TestIntegrationForkDocumentPatchGoldensWithTheRealValidator` (subtests `same_method`, `book`, `enrichment_override`);
  - `TestIntegrationForkPatchWithTheRealValidator`;
  - `TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet` (RV-4 (b)).
- **Mutant** (`mutant.log`, rc 1): `"general"` added to `valid_chunk_method` at
  `vendor/api/utils/validation_utils.py:728` (scratch copy) plus a scratch `manifest.json` with that file's `sha256` and
  `bytes` updated (`mut/`), both overlaid read-only. The worker started (no drift, no boundary error); the two sibling
  tests PASS; RV-4 (b) FAILs at its assertion: `chunk_method refusal = fork settings validator: forksettings: unknown
  chunk method: Unknown chunk method 'general'.` With the vendored model accepting the value, a second refusal (the Go
  `forksettings` layer) answers instead, and the test's message check catches the change of layer. Killed.
- **`vendor_tool.py verify`** on the worktree: rc 0, `verified: true` (`vendor_verify.log`). `static_dependency_complete:
  false` with 2 missing local imports is identical on the main checkout: pre-existing, not merge-caused.
- Worktree unchanged after the runs: `git diff --quiet` rc 0, `write-tree` `90b2358544c7`.

## Recipe correction (the plan's `/wt-sidecar` path is wrong)

The first real run (`real.log`) failed all three tests with `worker: no worker has started` after the 120 s budget.
Diagnosis (`debug.sh`, `debug.log`, a stderr wrapper as the interpreter): every worker start died with
`canonical-validate: isolated_source_required`. `canonical_bootstrap.isolate()` requires the sidecar to resolve to
exactly `/sidecar` (`vision_sidecar/canonical_bootstrap.py:294-297`). The worktree's `vision_sidecar` is now mounted
read-only **at `/sidecar`** with `FORK_VALIDATE_SIDECAR=/sidecar` (`run.sh`). It is still the tree under test, never the
main checkout's live mount. A direct module load in the same container (`probe2.sh`) took 4.3 s. B7 uses `run.sh` as
corrected.

## Mounts (`run.sh`; no `--volumes-from`)

`--rm --network none --read-only --tmpfs /tmp --user 0:1000`. Read-only binds: `.runtime/vision/{python,site-packages,
assets,rag-res,nltk-data,hf-cache}` at the ingestor's `/lab-*` targets; the worktree's `vision_sidecar` at `/sidecar`
and its `vendor/conf`, `vendor/rag/prompts` at `/lab-assets/conf`, `/lab-assets/rag/prompts`; the worktree source at
`/src` (`-w /src/internal/service/document` for the goldens); `doc_it.test` as the entrypoint.
