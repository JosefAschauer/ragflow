# Review — Gate SV slice SV-b (commit 0c32b2550), 2026-10-09

Scope: `git show 0c32b2550` + uncommitted SV-b lines in `docs/develop/go_lab_rebase_prompt.md` (L1) and
`docs/develop/go_migration_execution.md`. Reviewer: codex gpt-6.1-sol (profile: default), every claim re-verified by Claude against code, git blobs and test runs. Codex output: `/tmp/ragflow-go-codex-review-svb-7640e619.out` (verdict SHIP; tree left untouched).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | docs/develop/go_migration_execution.md:212 (working tree) | The SV-b checkpoint says "implemented (uncommitted, review pending)", but the vendor change is committed as `0c32b2550`; only the records are uncommitted. | Name `0c32b2550` and drop "uncommitted" when the records commit lands. | VERIFIED (Codex + Claude) |
| 2 | Low | docs/develop/go_migration_execution.md:212-217 (working tree) | The ledger checkpoint omits the operational prerequisite the commit message and `sv_b_report.md` "Live lab" state: the ingestor caches `{source_head, manifest sha256}` once per process (`internal/ingestion/service/fork_document.go:43-50,62-74,114`) and `ValidateResult` refuses any other provenance (`internal/visioncanonical/validate.go:178`), while each canonical child reads the live `manifest.json` (`vision_sidecar/canonical_bootstrap.py:385-402`). `ragflow-go-app-ingestor-1` StartedAt `2026-10-08T02:21:35Z` predates the commit (`2026-10-09T22:41:15Z`), so if its runner was already built every fork-profile parse now ends in `ErrResult` until it is recreated. | Record "recreate the lab ingestor before the next fork-profile parse" as an open action in the checkpoint (the ledger is where state lives). | VERIFIED (code + `docker inspect`, read-only) |

No Critical, High or Medium finding.

## Verified clean

1. **Vendor bytes and manifest.** All 11 vendored files are byte-equal to `git -C /home/jo/rf/ragflow_p1 show d0cfeec38:<path>`
   (sha256 on disk, in the commit and in the blob; byte counts equal). The manifest diff is exactly those 11 entries
   (10 changed, `test_text_sparse_inv171.py` added) plus `source_head` `2d3c63ea4…` → `d0cfeec3800d8eb0…`;
   `dependencies`, `excluded`, `format`, `runtime_resources` unchanged; no `dirty` entry. Stronger check: all 1234
   manifest entries equal their `d0cfeec38` blobs (none missing), so `source_head` is truthful for the whole tree.
   `d0cfeec38^` = `2d3c63ea42b5…`. The 4 files of `d0cfeec38` not vendored (3 docs, `scripts/verify_vision_rebase.sh`)
   are absent from the manifest. Manifest sha256 = `2b505a54…` (report). `test_vendor` passes in the lab runtime.
2. **Runtime no-op.** `EmbeddingUtils.attach_sparse_vectors` returns when `get_sparse_embedding_model()` is `None`;
   `_sparse_config` (`vendor/rag/utils/sparse_vector.py:84-93`) needs `settings.DOC_ENGINE_QDRANT` **and**
   `settings.QDRANT["sparse_model"] in {token, builtin}`.
   - Index mode (`canonical.py:379-387`): `isolate("index")` clears the environment before the fork import
     (`canonical_bootstrap.py:217`), so `DOC_ENGINE` defaults to `elasticsearch` (`vendor/common/settings.py:172-177`)
     and `QDRANT = {}` (`:216`; `init_settings()` only in `task_executor.py:3572` main, not called). The two reachable
     new writers are `embed_chunks` (`canonical_index.py:761`) and `_build_toc` (`:767`, in a thread). The only
     `DOC_ENGINE_QDRANT` flip, `vision_engine` (`canonical_index.py:512-523`), refuses a non-empty `sparse_model` at
     entry, so even the TOC thread running concurrently with the vision flip sees `sparse_model == ""` → disabled.
   - Query mode sets the triple (`canonical_query.py:545-549`) but loads `QUERY_MODULES`
     (`canonical_bootstrap.py:420-432`) and reaches none of the changed writers; `TokenSparseEmbeddingModel`,
     `_sparse_config` and `get_sparse_embedding_model` are unchanged, so query encoding is unchanged.
   - Plan/admit import `chunk_post_processor` (now also `embedding_utils` → `sparse_vector` → `common.string_utils`,
     which imports only `html`, `re`; `chunk_embedding_text` is vendored at `vendor/common/string_utils.py:134`): no
     cycle, no missing name; they call configuration predicates only. Validate is untouched.
   - Start-up weight: the new top-level import in `chunk_post_processor` (`embedding_utils`) adds no new dependency to
     the plan/admit closure: `embedding_utils` imports `numpy`, `common.string_utils`, `common.token_utils` and
     `rag.utils.sparse_vector`, all already loaded at `2d3c63ea4` (`chunk_post_processor` imported
     `rag.nlp.rag_tokenizer`, `rag.nlp.search` → `rag.utils.sparse_vector`, and `common.token_utils`).
   - Long-lived API workers (query, admit) started before the commit keep the old modules in memory; no lazy import of
     a changed module is reachable from their request paths (the vendor's lazy imports of the changed modules are on
     RAPTOR, structure-merge, deletion and API-app paths), so no mixed-version `ImportError`; their provenance is
     recorded, not compared (`internal/forkquery/worker/process.go:44`).
3. **Goldens.** `fork_settings_golden.json`: only `header` differs (`manifest_source_head`, the
   `chunk_post_processor.py` source digest, and `_parser_config_compilation_template_group_ids.lines` 449/474 →
   450/475 with its piece `sha256` `58b4eedf…` unchanged); `helpers` equal. `q1_retrieval_goldens.json`: only
   `vendored_source_head` differs; the other 9 top-level keys equal. `test_fork_settings_golden test_retrieval_goldens`
   pass in the lab runtime.
4. **Stale provenance pins (question 4).** Not a defect. `runner_test.go:32` validates the recorded fixture
   `forkrun/testdata/fork_canonical_docling_outline.json` against the provenance it was recorded under
   (`2d3c63ea4…`/`e7050632…`, which is truthful for that recording); `runner_test.go:257-258` and
   `fork_redelivery_test.go:121-122,188-189` are fake-runner provenance, self-consistent with the fake sidecars.
   No test reads the live manifest for these. The only runtime comparison against a recorded head is the ingestor's
   per-process cache (finding 2); there is no persisted head that would fail a parse after a restart. The other
   runtime manifest readers (`cmd/fork_retrieval.go:56`, `cmd/fork_admission.go:40`) read it at start-up for the
   catalog and do not compare provenance; `internal/forkquery/labdata` reads its own export manifest.
   The plan (v2 SV-b, finding 8) asked for the pins in the same commit; the deviation is recorded in
   `sv_b_report.md` Deviations 1 and in the ledger checkpoint.
5. **`test_vendored_inv171.py`.** Runs both vendored test files with pytest in a child interpreter on a
   sha256-checked copy of the vendor (cwd = copy, `pythonpath = ["."]` from the vendored `pyproject.toml`, so the copy
   is what is imported); the conftest's `os.makedirs(<repo>/ragflow_deps/nltk_data)` lands in the copy, which
   `addCleanup` removes; the child gets its own environment, so the parent process is not polluted. Cannot pass
   vacuously: rc 0, last line must contain exactly `29 passed` (the `(?<!\d)` guard rejects `129 passed`) and none of
   failed/skipped/xfail/xpass/deselected/error. It skips outside `/lab-python` + `/lab-assets` (by design; the lab
   runtime command runs it: `... ok` in this review). Mutation results are the report's (embed-chunks attach deleted →
   3 failed; TOC attach deleted → 1 failed); not re-run here.
6. **L1 (working tree, `go_lab_rebase_prompt.md:21,34-41`).** Accurate: head `d0cfeec38`, direct child of
   `2d3c63ea4`, 11 files (9 code, 2 tests), 3 docs + `verify_vision_rebase.sh` not allowlisted, no-op at
   `model is None`, later P1 commits (inv-172 `26c8d8013`) excluded. The working-tree `vision_sidecar/CANONICAL.md`
   diff belongs to the plan-before-purge slice (admit worker, `content_hash` deviation), not to SV-b; not reviewed here.
7. **Open caveats (not findings).** Whether the running ingestor already built its runner is unproven (the report's
   evidence; this review only confirmed the container start time). `test_vendored_inv171` is not in the standard
   sidecar suite command of the session brief; unless it is added there, the pin does not run.

## Tests touched / run

- `vision_sidecar/test_vendored_inv171.py` (new). Lab runtime: `test_vendor test_vendored_inv171` → `Ran 20 tests`
  `OK` (the `fatal: Needed a single revision` line is a negative `UpdateTests` case's git stderr);
  `test_fork_settings_golden test_retrieval_goldens` → `Ran 38 tests` `OK (skipped=1)`.
- Go (`builder-test.sh ... -count=1`, rc 0, on the working tree, which also carries another slice's uncommitted
  `internal/ingestion/forkrun/purge.go` and `internal/service/document/*` edits): `internal/forkquery/route`,
  `internal/ingestion/forkrun`, `internal/ingestion/service`, `internal/forksettings`, `internal/forksettings/validate`,
  `internal/visioncanonical` all `ok`.

## Verdict

SHIP WITH FIXES — the commit itself is correct and a runtime no-op for the computation; the two fixes are to the
uncommitted ledger record (name the commit; record the ingestor-recreate prerequisite as an open action) and the
recreate must happen before the next fork-profile parse.
