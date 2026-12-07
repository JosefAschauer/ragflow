# Review sol r2 (final round): git diff f08e73deb cd3cc3bad -- vision_sidecar/

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.174.0), every claim re-checked by Claude against the code.
Codex ran read-only; `git status --short` afterwards shows only the pre-existing invoker changes
(suite_diff_u0_vs_tip.tsv, suite_tip.json, .codegraph/, .serena/). Lab and mutant results are the invoker's runs.

## Impact checked

- `Conn._read_fails` (test_canonical_enrich.py:1300-1306): callers `Conn.index_exist` (:1308) and
  `Conn.index_exist_strict` (:1315). The double lives inside the lab child source, which CodeGraph does not index as
  symbols; Codex and Claude read the callers directly.
- `Conn` construction: one site, :1519 (`Conn(spec, LOG)`). `spec()` (:1561) forwards `**changes`; only the
  `text_probe_fails` spec (:1954-1955) passes `first_read_fails`.
- Vendored `index_exist_strict` callers reached by run_lab enrich runs (codegraph `callers`/`impact` by Codex, literal
  grep + read by Claude): loader artifact_enrichment.py:163; `probe_group_gc_indexes` :1870-1877 (text + stamped
  vision); GC helpers take `present=gc_present` from task_handler.py:920-928, so their fallback probes are bypassed;
  the raise_errors branch task_handler.py:1255-1256.
- Vendored non-strict `index_exist` callers: task_handler.py:1258 (raise_errors False branch) and the restitch loop
  artifact_enrichment.py:1556. Both pass a name built by `search.index_name` / `vision_index_name` (strings).
- Golden `vendored_source_head`: per invoker, no other reader (test_canonical_query.py, harness/q1_fake_gateway.py,
  internal/forkquery/route/*.go); reader is test_retrieval_goldens (13 ran, OK).

## Findings

None. No verified defect in the round-two diff.

## Narrow questions

1. Default behaviour (VERIFIED). With `first_read_fails` None, `_read_fails(name)` is True only for `name is None`.
   For `index_exist(None)` the old body already returned False; for `index_exist_strict(None)` the old code already
   raised (`None == self.strict_probe_fails` with default None). So the change is a no-op for every spec that does not
   set the key, for any name. Every reached caller passes a string name, so even that edge is unreachable.
2. Golden bytes (VERIFIED by command): `git show f08e73deb:...q1_retrieval_goldens.json | sed 's/22bb6433.../de13f98d.../'`
   is `cmp`-identical to the cd3cc3bad blob; the old hash occurs once. The new value equals the manifest source_head.
3. Docstring and cell (VERIFIED). The docstring (:1944-1946) now describes the transient case that round 1 F2 asked for:
   the loader's first text read fails; under the mutant it is read as "no index", the GC's later strict probe answers
   and deletes the stale GROUP point. The invoker's mutant run shows exactly that ("1 stale GROUP points GC'd",
   outcome 'done'), and the cell's assertions (outcome None, ConnectionError/runtime_failure, strict journal
   `["ragflow_tenant"]`, empty delete/insert/payload/version logs, :1957-1964) fail it. No non-strict
   `index_exist("ragflow_tenant")` precedes the loader in the committed path: if one did, it would consume the
   injection, the strict probe would answer, and the cell's error assertions would fail; the lab run is green.
   F1: `@unittest.skipUnless(LAB_RUNTIME, ...)` is present at :1942, matching the sibling lab classes.

## Remaining risk

- The cell does not itself assert that the loader's text read was strict (it relies on the run failing). A future
  vendored read of the text index ahead of the loader would consume the one-shot injection and turn the cell red
  rather than silently green, so it fails loud. Pre-existing design choice of round 1 option (a); not a regression.
- `_read_fails(None)` matches a None name when unset; unreachable (string names only) and behaviour-identical to the
  pre-diff double. Pre-existing; not a regression.

## Tests touched

vision_sidecar/test_canonical_enrich.py (Conn double, LabProbeFailureTests decorator, docstring, spec key);
vision_sidecar/testdata/q1_retrieval_goldens.json (vendored_source_head only). No tests run by this review.

## Verdict

SHIP. Round 1 F1 and F2 are resolved; round 2 closes the review loop.
