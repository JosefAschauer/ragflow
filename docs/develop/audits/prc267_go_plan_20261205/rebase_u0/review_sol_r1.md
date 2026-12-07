# Review sol r1: git diff 3521b1f4d f08e73deb (52d8687da, f08e73deb)

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.174.0), every finding re-checked by Claude against the code.
Raw Codex output: /tmp/ragflow-go-codex-review-prc267u0.out. Codex left the tree unchanged (git status).

## Impact checked

- `Conn.index_exist_strict` (test double, test_canonical_enrich.py:1304). Vendored callers reached by the lab run:
  the loader `artifact_enrichment.py:163` (`index_exist_strict(index_nm, kb_id)`, positional), `probe_group_gc_indexes`
  `:1870-1877` (`bool(index_exist_strict(index_nm, kb_id))` for text + `vision_index_name(..., generation=vision_stamp)`),
  the no-`present` fallbacks in `gc_stale_group_points` (`:1908`) and `gc_stale_member_stamps` (`:1975`), called from
  `task_handler.py:920-928` with `present=gc_present`. Real contract: `QdrantConnection.index_exist_strict(index_name,
  dataset_id=None) -> bool`, raises on transport failure; `index_exist` swallows and returns False
  (`vendor/rag/utils/qdrant_conn.py:1414-1424`). Tools: Codex used the `codegraph` CLI (index initialized); Claude
  used grep over vendor for the literal call sites and read each one.
- `one()` LOG keys (:1504): adding `index_exist_strict` only adds a journal key; no existing reader iterates all keys.
- `plan_enrichment_golden.json` header `sources`: reader `test_enrichment_golden_sources_are_the_vendored_files`
  (test_canonical_plan.py:244-253) recomputes the vendored digests; the Go reader `internal/visioncanonical/plan_test.go`
  reads only cases (per brief; passes at f08e73deb).

## Findings

### F1
- UNIT: LabProbeFailureTests (RC-489 cell)
- VERDICT: Medium, VERIFIED
- REASON: The new class lacks `@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")`, which
  every sibling lab class carries. The module declares a host tier (docstring :4-9). Outside the lab runtime,
  `setUpClass` runs `run_lab`; the child raises `BoundaryError("isolated_python_required")`, prints no `RESULT:`, and
  `run_lab` raises AssertionError, so a host run of the module now errors instead of skipping this class.
- EVIDENCE: test_canonical_enrich.py:1931 (no decorator) vs :1578, :1902, :1991, :2191; canonical_bootstrap.py:293-294;
  run_lab :1545-1546.
- SCOPE: add the sibling decorator at :1931. Nothing else.

### F2
- UNIT: LabProbeFailureTests / Conn double (RC-489 mutant fidelity)
- VERDICT: Low-Medium (test fidelity; requirement 3 as worded is met), VERIFIED by reading the code path, not run
- REASON: The cell kills the RC-489 mutant only because the double is internally inconsistent: during the injected
  outage `index_exist("ragflow_tenant")` still returns True while `index_exist_strict` raises. With store-faithful
  semantics (Qdrant's `index_exist` returns False on a failed read) the mutant loader returns [] (ungrouped, no
  inserts), then `probe_group_gc_indexes` raises the same persistent ConnectionError on its first strict text probe
  before any delete or stamp: `error`, `index_exist_strict == ["ragflow_tenant"]` and all-empty mutation logs all hold,
  so the mutant survives. The hazard the class docstring names (ungroup, then the GC deletes every GROUP point) needs a
  transient failure: the loader's read fails, the GC's later probe succeeds. The cell does not model that.
  The exact list `["ragflow_tenant"]` is not brittle but does not discriminate the mutant either (the mutant also
  yields one strict text probe, from the GC).
- EVIDENCE: test_canonical_enrich.py:1300-1310 (double), :1944-1951 (assertions); artifact_enrichment.py:163, :1870-1877;
  qdrant_conn.py:1414-1424; brief: mutant fails only via "GROUP inserts present".
- SCOPE: test double + this cell only. Either (a) fail the first existence read of `strict_probe_fails`, strict or not,
  with `index_exist` returning False on that failed read (Qdrant semantics) and later reads succeeding; then the
  mutant ungroups, the GC probe succeeds and deletes the stale GROUP point, and `deletes == []` kills it; or (b) keep the
  persistent failure, make `index_exist` return False for the failing name, and assert the loader never made a
  non-strict text probe (`"ragflow_tenant" not in log["index_exist"]`, after confirming no legitimate non-strict text
  probe precedes the loader). Re-run the RC-489 mutant afterwards.

## Verified clean

- Q1: the double's `index_exist_strict(name, kb=None)` accepts the positional `(index_nm, kb_id)` all callers pass,
  returns bool presence with the same truth table as `index_exist`, raises a non-Boundary exception on injection,
  and journals under its own key. Matches the vendored contract for these cells.
- Q2 (Q4): `assertEqual(set(log["index_exist_strict"]) - {"ragflow_tenant"}, {named})` pins the GC's vision probe name
  without fixing order or count; the brief's `vision_stamp + 1` mutant fails it. `assertIn(named, ...)` is implied by the
  equality (redundant, harmless; it gives the clearer failure message observed).
- Q2 (requirement 3): the cell asserts failure (`outcome is None`, error class/message, `runtime_failure:` code), no
  delete/insert/payload change, no version stamp. Matches F4's wording.
- Q3: vendored `rag/utils/vision_rag.py` sha256 = cb5ca13f...e7 (recomputed), `common/constants.py` = d43247c8...b8
  unchanged; only one golden line moved; cases untouched.
- Q4: no existing assertion removed or loosened; the Q4 cell only gains two assertions; the LOG gains one key.

## Note (not a finding)

- The brief cites test_canonical_plan.py:986 for `test_enrichment_verdict_equals_the_forks_functions`; at f08e73deb it is
  at :1109. Fix the citation where it is recorded.

## Tests touched

vision_sidecar/test_canonical_enrich.py (double, LOG key, Q4 cell, new LabProbeFailureTests);
vision_sidecar/testdata/plan_enrichment_golden.json (one digest). No tests run by this review.

## Verdict

APPROVE WITH CHANGES (F1 required; F2 recommended so the RC-489 pin bites through store-faithful semantics).
