# Review: Q1-e3 production-bug fixes (F-Q-19, F-Q-20, F-Q-21), implementation

Reviewer: codex gpt-6.1-sol (profile: default), each finding re-verified in-model against the code; R6-R9 are
in-model additions.

Scope: uncommitted working tree on spike/go-qdrant-rc1 against HEAD ba036d966 (`git diff` plus untracked files,
excluding .codegraph/ and .serena/). Contract: q1e3_prodbug_fix_plan.md (v1, v2 R-1..R-12.6, v3 V2-1..V2-8,
implementation notes), the two prior plan reviews, q1e3_prodbug_fix_report.md, production_bug_register.md.
Read-only review: no lab window, no production access. Codex left the tree unchanged (`git status` identical apart
from this file).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R1 | High | vision_sidecar/harness/q1e_prodbug.py:383-386, 406-410 | The oracle tree is cached under a digest of the restored vendor manifest only. Non-vendor tracked files (harness/q1e_prod_retrieval.py, canonical_bootstrap.py, lab_imports.py, conf) are copied only when the directory is first created, and reuse verifies only vendor/. Scenario: the oracle is materialised, q1e_prod_retrieval.py is fixed later, and the next P2/P4 mounts the stale harness on the production side. The record (manifest_sha256) cannot show this. | Key the directory on a digest over every copied (path, bytes), or record per-file digests of the non-vendor files and verify them on reuse (refuse or rebuild on mismatch). | VERIFIED |
| R2 | Medium | vision_sidecar/harness/q1e_data_gates.py:334-340 (fq21_problems) | Plan §3.3 says "Both sides must be equal; any new id fails the gate for review". The code checks only production == lab. Scenario: a new markup-only or whitespace-only row appears on both sides (equal re-ingest), and the gate passes without review. | Compare `none_unmatched` with a recorded, dataset-scoped baseline (today: the one TCM id 330c12bd-...). Stop on any id outside it, as well as on prod != lab. | VERIFIED |
| R3 | Medium | vision_sidecar/harness/q1e_fq20_recompute.py:60-61 | The recomputation compares raw `QdrantConnection.get_highlight` output with the recorded API highlight. search.py:2731 passes that highlight through `remove_redundant_spaces`. Probe: `Yin - <em>Yang</em> : x` becomes `Yin-<em>Yang</em>:x`, and `( <em>tea</em> )` becomes `(<em>tea</em>)`. So fq20_row fails every genuine F-Q-20 difference whose sentence has `-`, `:`, quotes or brackets. This fails closed, but the deviation cannot be asserted on those cases. test_s6 does not cover it (no punctuation). | Apply that side's `common.string_utils.remove_redundant_spaces` to each mark in the child. Pin it with content that has punctuation. | VERIFIED |
| R4 | Medium | vision_sidecar/harness/q1e_driver.py:2487-2490 (fq20_job) | Seed, seed_probe and oracle path always come from the windowed `p4_<T4L>/result.p4.json` `prod` section. After `blocks relabel --phase p4-prod` plus `prod-rerun`, the responses come from `p4_<T4P>/prod`, which has its own hash_seed, probe and oracle at the top level of `p4_<T4P>/prod/result.p4.json` (block_phase_results:3699-3704). The old seed and probe match each other, so `seed_probe_ok` is true while the recorded production highlights come from another process. This usually fails. A coincidental match would assert F-Q-20 without a valid pin. | Pick the production result as block_phase_results does: if the T4P label differs from T4L, read `paths["p4_prod"]/result.p4.json` at the top level. Pin it with a split-label test. | VERIFIED |
| R5 | Low | vision_sidecar/harness/q1e_data_gates.py:293-300 (embeds_as_none) | This does not reproduce `chunk_embedding_text` (vendor/common/string_utils.py:134-145). (a) With `question_kwd=[""]`, Python's `"\n".join(...) or content` falls back to content, but the harness classifies the row as None. (b) With a markup-only label (e.g. `"</td>"`) and empty content, Python strips the markup to "None", but the harness returns False because the label is truthy. Impact today is nil (question_kwd is absent everywhere; labels are not markup), and the error is symmetric across sides. Still, the once-per-run gate can misclassify. | Run the vendored `chunk_embedding_text` source the same way strip_markup is run, and test the result against `"None"`. | VERIFIED |
| R6 | Low | vision_sidecar/harness/q1e_driver.py:3536-3544 (v3_explained) | The `fq21_s16` label matches on "POST <path>" only (the text collection's points/scroll path) and ignores the size of p1 - p2. Scenario: one S16 attributed in a case, plus an unrelated extra lab scroll on the same collection (group lookup or hydration with a different body). That count flag is also labelled fq21_s16 instead of unexplained. (`body_difference` already had the same path-level weakness; this widens it to a new label.) | Label only the flag keys of the attributed lab entries (keep the scroll's key on the s16 row), and require p1 - p2 <= the number of s16 rows for that key. | VERIFIED |
| R7 | Low | internal/ingestion/forkindex/gateway.go:756-771 | `countBlankText` counts every `content_with_weight == ""` point as "empty" whatever its questions or label are. The comment says these are "excluded from text similarity at query time", which is true only for the Python `unembedded` class (also no questions and no label). Markup-only rows are not counted. Log only; no behaviour impact. | Count the three Python classes (unembedded, whitespace, markup_only) with the same predicate, or fix the comment and the kind names. | VERIFIED |
| R8 | Low | vision_sidecar/vendor/rag/utils/qdrant_conn.py:63-83 | `is_unembedded_text` (in-memory, applied again as `_matches_condition` to every store hit) treats `question_kwd == ""` as blank. The store-side `IsEmptyCondition(question_kwd)` does not match `""`, so the store returns the row and the post-filter drops it. This breaks the "one condition, one answer" docstring. Unreachable with today's data (question_kwd is a list or absent). | Make `_blank` for question_kwd `value is None or value == []`, so it mirrors is_empty. | VERIFIED |
| R9 | Low | internal/service/nlp/synonym_test.go (TestSynonymLookupMatchesSharedGolden) via wordnet_helpers_test.go:28-33 | The Go half of the shared synonym golden calls t.Skip when WordNet data is not in the repo. The default `bash build.sh --test` therefore does not enforce the Go/Python order parity. It ran only with WORDNET_DIR set (go_unit.log). This is the existing `requireWordNetData` convention of the nlp tests, not something this change introduced. | Keep the env guard, but make the golden test's skip fail when an explicit CI flag is set, or record it as a manual/integration requirement in the ledger. | VERIFIED |
| R10 | Low | vision_sidecar/vendor/rag/utils/qdrant_conn.py:1664-1665 (update) | `_log_blank_text_rows` classifies the partial `new_value`. An update that sets only `content_with_weight: ""` is counted as `unembedded` even when the stored row has questions or a label. Log only. | Classify after merging with the stored payload, or log the update as "content cleared" without a class. | VERIFIED |

## Verified clean

- Recorded fixture: with the clause removed from internal/forkquery/testdata/recorded_requests.json, the requests
  equal HEAD exactly. There are 50 clauses, one per leaf, always the last must_not entry, all on text `points/query`
  leaves; the provenance string was extended. (Checked independently by Codex and in-model.)
- Clause symmetry: the Python `unembedded_text_filter` serialisation, the Go `unembeddedTextClause` const and
  testdata/fq21_unembedded_clause.json are pinned byte-equal (TestUnembeddedClauseMatchesTheSharedFixture). Go
  `checkMustNot` admits exactly one DeepEqual copy on `textSearchLeaf` only (S2/S10/S13/S15 prefetches, S14). Python
  adds the key only for non-vision, non-metadata indexes with a dense or sparse expression (qdrant_conn.py:1437-1440).
  Scroll, by-id, S16, group and vision legs carry no clause. `fq21_normalise` strips exactly `"," + clause` once per
  leaf and records anything else as missing or unexpected.
- Oracle mount: every production harness launch goes through `prod_harness_phase` with the default `Harness`. That
  covers P2, P4 and prod-rerun, and they materialise and mount the oracle tree. Only `cmd_probe_sockets` mounts the
  live tree (a socket probe, not retrieval). The oracle replaces exactly the five lab_change files with committed fork
  blobs (sha256 equal to `fork_sha256`), recomputes dependencies, runs vendor_tool.verify and refuses any remaining
  lab_change.
- Manifest: all five vendored edits carry lab_change records whose fork_sha256 equals the HEAD sha256.
  test_vendor.py pins the exact set, and `plan_update` refuses a re-vendor without `--allow-lab-change`.
- No `__pycache__` or `.pyc` in vendor/. canonical_bootstrap and lab_imports set `dont_write_bytecode`.
  `q1e_data_gates.strip_markup` execs the source without importing it. The recompute child runs with `-B`.
- Tests and production: every test caller of `data_gates`, `take_snapshot`, `phase_snapshot` and `fq21_counts` injects
  the production and lab callables or mocks them (test_q1e3.gates_args `fq21={}` plus `take`; test_q1e3_prodbug:517
  passes both). Real production calls exist only on the driver path, through urllib with timeout=900 per request (no
  outer `timeout` wrapper, as the implementer's report notes).
- F-Q-19 verdict paths: `fq19_row` returns `incomparable` before any pass. `prodbug_deviation_row` ranks
  failed > incomparable > asserted. `full_matrix_verdict` requires `not incomparable`. The P2 exemption needs a 400
  naming Qwen2VLProcessor and an over-bound image in R's own request, one occurrence per entry.
- search.py: refused images are closed and dropped. A refused candidate without text goes unscored and sorts to the
  end of the reranked block in RRF order (the existing `-inf` key). Highlight keywords use insertion order. synonym.py
  uses WordNet sense order with first occurrence kept. Go synonym.go does the same, lower-cased the way NLTK names
  synsets.
- P2 exemption `ok`: after the exemption, `ok` is recomputed (q1e_driver.py:1956) with exactly
  phase_acceptance's scope (`result["ok"]` and no occurrence_non2xx, q1e_driver.py:1907). The final `result["ok"]` still
  folds in refusals, startup failures, aborts and secret hits (1962-1963). No narrowing.
- Re-anchored mutants B17, B66, B71, G5, F2-10 and F3-1 keep their original semantics on the new lines.

## Tests touched

Go: forkquery/gateway_test.go, forkindex/gateway_test.go, nlp/synonym_test.go, nlp/wordnet_test.go. Python:
test_q1e3_prodbug.py, test_prodbug_{empty_content,rerank_refusal,synonym_order}.py, test_q1e3.py,
test_canonical_query.py, test_retrieval_goldens.py, test_vendor.py, testdata goldens, and the mutation runners
q1e3_prodbug_mutation_check.py plus q1e2/q1e2b/q1e3 (re-anchors and file copies). Not re-run by this review (read-only).
The implementer's logs under q1e3/verify/prodbug/ report green, with pre-existing failures outside the scope.

## Verdict

ACCEPT-WITH-FIXES. None of the defects changes production behaviour, and none lets a broken lab fix pass silently.
R2-R4 fail closed or under-gate, and R1 can mount a stale production harness. R1-R4 are preconditions for the re-run block (plan §6), not follow-ups.
R5-R9 can follow. (Codex verdict: DO NOT SHIP, driven by R1 and R2 as High; I rate R2 Medium because both sides read
the same data and the gap is a missing review trigger, not a wrong comparison.)

## Re-review (fix round 1)

Reviewer: codex gpt-6.1-sol (profile: default), each finding re-verified in-model against the code; F2 and F3 are
in-model additions.

Scope: the same uncommitted working tree after fix round 1 (q1e3_prodbug_fix_report.md, "Fix round 1"). Read-only:
no tests, no mutation runs, no lab window, no production access. Codex left the tree unchanged (`git status` identical
before and after).

### Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | vision_sidecar/harness/q1e_prodbug.py:395-398, 429-440 | R1 incomplete: `tree_sha256` covers the copied bytes and `oracle["files"]` only, and `_tree_matches` checks that `manifest.json` exists but not its bytes. The manifest's other top-level fields (`source_head`, `excluded`, `runtime_resources`, `format`) are in neither, and `vendor_tool.verify` does not check `source_head`. Scenario: only the live manifest's `source_head` changes (a re-vendor that leaves the bytes alone). The old directory is reused, and canonical_bootstrap.py:301/420/467 reports the old `fork_commit` as the production-side provenance. Retrieval behaviour is unaffected. | Build the full restored manifest (dependencies included) before keying, put its rendered bytes into the digest, and compare them in `_tree_matches`. Pin with a metadata-only change, plus a mutant. | VERIFIED |
| F2 | Low | vision_sidecar/harness/q1e_driver.py:3546-3561 | R6 incomplete: the attributed S16 rows are part of `differing_pairs` (`return pairs + s16_rows`, q1e_driver.py:3041), so their scroll path enters the path-level `differing` set. A count flag on another scroll key on the same collection, or one call more than the attributed scrolls, is no longer labelled `fq21_s16`, but it now lands on `body_difference`. That label is not `unexplained`, so V3 stays non-failing, which is the R6 scenario. test_q1e3_prodbug.py:171-177 records this: the "another-key" flag returns `unexplained` only after the pairs' paths are rewritten to `/x`. | Build `differing` from pairs whose attribution is not `downstream_fq21_s16`. Keep genuine downstream pairs on the same path. Assert `unexplained` for `flag(1, "another-key")` and `flag(2)` against the real `a_row`. | VERIFIED |
| F3 | Low | vision_sidecar/harness/q1e3_prodbug_mutation_check.py:423 | The Go mutant group runs through `Q1E_BUILDER`, which defaults to `$TMPDIR/builder-test-wn.sh`. That script is not in the repository. The Go kills reported for R7-a/R7-b/Z6/Z6b (8/8) can only be reproduced from a host-local file. The PASS-without-SKIP baseline check (lines 432-434) is sound. | Check the builder wrapper in (the R9 invocation, parameterised by package and BUILDER_EXTRA), or fail with a clear message when it is missing. | VERIFIED |

No other regression was found in the touched code: `fq21_problems` with the baseline, `embeds_as_none`, the
baseline file, the recompute `remove_redundant_spaces`, `p4_prod_result`/`fq20_job`, the Go `countBlankText`, or the
vendored `is_unembedded_text`/`blank_text_class`/`_log_cleared_content`.

### R1-R10 status

| R | Status | Evidence |
|---|---|---|
| R1 | fixed for copied files, pin sound. Manifest metadata still open (F1) | Every tracked non-manifest file's bytes are keyed and compared on reuse. A tampered tree is rebuilt, and it is checked again before return. R1-a and R1-b each break the behaviour that `test_a_later_edit_…` asserts. |
| R2 | fixed + pinned | `fq21_problems` stops on any `none_unmatched` id outside the per-dataset baseline, on each side. A dataset missing from the baseline fails closed. R2-M removes exactly that branch. DG3's pin no longer depends on the baseline. |
| R3 | fixed + pinned | Each child imports its own tree's `remove_redundant_spaces` and applies it to each mark, as search.py:2731 does. The punctuated S6 chunk tells the forms apart, and FR2 removes the call. |
| R4 | fixed + pinned | `p4_prod_result` chooses the same way `block_phase_results` does (q1e_driver.py:3715-3720). `prod_harness_phase` writes `hash_seed`, `seed_probe` and `oracle` at the top level of the rerun's result. R4-M is killed by the split-label test. |
| R5 | fixed + pinned | It runs the vendored `chunk_embedding_text` itself. Wrapping a string `question_kwd` in a list gives the same result as the production call in every case. R5-M breaks the markup-label case. |
| R6 | narrowed + pinned (R6-a). Scenario still non-failing (F2) | The `fq21_s16` label needs the flag's key in the attributed `lab_key`s and `0 < p1-p2 <= count`. Scroll keys are not rekeyed (`fq21_key_map` maps only stripped query entries), so the key spaces match. |
| R7 | fixed + pinned | `noQuestions`/`noLabel` mirror is_empty (missing/null/[]) and the label test (missing/null/""). Counting happens only after the whole body is admitted. R7-a and R7-b now compile and both change the asserted counts. Log only. |
| R8 | fixed + pinned | Vendor `_no_questions` and the harness `is_unembedded_payload` both accept None or [] only. R8-M is killed by e6. The manifest's `qdrant_conn.py` sha256/bytes match the file (52718bf6…), and `fork_sha256` is still the HEAD blob. |
| R9 | accepted as an env requirement, no pin | The skip convention is kept. The mutation tool refuses a SKIP baseline. The invocation is recorded in the fix report but not yet in go_migration_execution.md. Without `WORDNET_DIR`, `bash build.sh --test` still does not enforce the Go half of the golden. |
| R10 | fixed + pinned | `update()` logs blank new content by content alone (`content_cleared`/`whitespace`/`markup_only`) and never says unembedded. Vision and metadata indexes are skipped. R10-M is killed by e7. |

### Oracle restoration

Checked against the manifest and git: all five `lab_change` entries have sha256/bytes equal to the live files, and
each `fork_sha256` equals the HEAD blob. `materialise_oracle` replaces exactly those five vendor paths with the
committed blob of that sha256 (`git_blob_for` reads history only, never the working tree). It copies every other
tracked sidecar file byte for byte, restores the five manifest entries with no `lab_change`, recomputes dependencies,
runs `vendor_tool.verify` on the staged tree and again on the returned tree, and refuses any remaining `lab_change`.
No production-side file depends on an untracked file: q1e_prod_retrieval.py imports only the standard library at the
top level, and the untracked additions are lab or test files. No materialised oracle exists on disk to compare
against, so this conclusion comes from the code and the blobs, not from a built tree.

### Verdict

ACCEPT-WITH-FIXES. R2-R5, R7, R8 and R10 are fixed and pinned. R1 and R6 are fixed for the stated mechanism but
leave the residuals F1 (stale manifest provenance on reuse) and F2 (the extra scroll is explained as
`body_difference`). F3 affects how the Go kills can be reproduced. All three are Low. None changes production
behaviour, and none lets a broken lab fix assert a deviation. F1 and F2 are small and should go in before the re-run
block, since both touch evidence it records. F3 and the R9 ledger entry can follow. Codex verdict:
ACCEPT-WITH-FIXES, on F1 alone.

## Review (fix round 2)

Reviewer: codex gpt-6.1-sol (profile: default). Every point re-verified in-model against the code.

Scope: the fix-round-2 hunks of the uncommitted working tree (q1e3_prodbug_fix_report.md, "Fix round 2"):
`materialise_oracle`/`_tree_matches` (q1e_prodbug.py:361-447), `v3_explained` (q1e_driver.py:3540-3568),
`OracleTests.test_a_manifest_metadata_change_is_never_served_stale` and the S16Tests assertions
(test_q1e3_prodbug.py:162-174, 489-509), mutants R1-b/F1-a/F1-b/F2-M and the builder default/refusal
(q1e3_prodbug_mutation_check.py:154-185, 435-457), docker/go-lab-test.sh and the README "Unit tests" section.
Read-only: no tests, mutation runs, builds, lab window or production access. Codex left the tree unchanged.

### Findings

None.

### Verified clean

- **F1 fixed.** `meta` (q1e_prodbug.py:398) is taken after the fork entries are restored. The only later change to
  `oracle` is `dependencies` (line 414), and `meta` leaves it out. The closure is computed from the copied vendor
  bytes and `sorted(oracle["files"])` by `vendor_tool.dependencies`, and vendor_tool.py is itself a keyed tracked
  file, so leaving it out loses nothing. `render_manifest` is just `json.dumps(indent=2, sort_keys=True)`. The source
  manifest is JSON-loaded and holds only str, int and bool values, so the on-disk manifest of a new tree always loads
  back equal to `meta`: no false rebuild or refusal. `_tree_matches` still runs the file-set and byte checks before
  the manifest comparison.
  Caveat (fail closed, not a defect): a reused tree whose `dependencies` alone was altered passes `_tree_matches`.
  `vendor_tool.verify` (line 423) then raises instead of rebuilding.
- **F2 fixed.** `differing` drops `downstream_fq21_s16` pairs. Genuine downstream pairs on the same path still
  explain. q1e_driver.py:2898 and 3547/3552 are the only consumers of `differing_pairs`. The test asserts
  `unexplained` for `flag(1, "another-key")` and `flag(2)` against the real gate (a) row.
- **Mutants.** Each search string matches the source once. F1-a (key on `oracle["files"]`) puts both runs under one
  key, so `assertNotEqual((tree1, sha1), (tree2, sha2))` fails. F1-b (`return True` on the manifest line only) leaves
  the tampered `source_head` in place: verify does not check it, so the final assertion fails. F2-M restores the path
  explanation, so `flag(1, "another-key")` comes out `body_difference`. Re-anchored R1-b (`if False:`) serves the
  tampered h.py, and line 419 then raises. The main session's logs record 48/48 host and 8/8 Go kills (not re-run here).
- **F3 fixed.** `BUILDER` defaults to the checked-in docker/go-lab-test.sh. A missing file returns 2 with a message
  before any run. Baselines still need `--- PASS` and no `--- SKIP`.
- **Wrapper.** `${BUILDER_EXTRA:-}` is safe under `set -u`. The unquoted expansion is intended (one `--mount` arg;
  the mkdtemp path has no spaces on this host). The zip's top level is `wordnet/`, so `$WN/wordnet/index.noun`, the
  `/build/wordnet` mount and `WORDNET_DIR` agree. A half-extracted staging dir is removed on the next run. An
  incomplete `$WN` is refused, never reused. The mounts match the README build recipe. The overlay targets existing
  files under the read-only `/src` bind, so docker creates no mount point. `build.sh --test "$@"` passes the package
  and the `-run` flags to `go test`.
- **AGENTS.md.** The wrapper is bash plus `unzip`. The only new Python is under the vision_sidecar exception.

### Notes (not defects)

- R9: the wrapper is documented in docker/README.go-lab-build.md. go_migration_execution.md still has no entry for
  it, and plain `bash build.sh --test` still skips the Go half of the synonym golden.

### Verdict

SHIP. F1-F3 are fixed and pinned, and the mutants break their tests. Codex verdict: SHIP.
