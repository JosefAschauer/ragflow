# Review r1 of 58b1afa06 (vendor fork 1a9bd5660; Go Select zero reason)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.171.0, read-only, exit 0; every finding re-verified in-model.
Status: FINAL.

## Impact checked

Codex: codegraph initialised; `impact` + `callers` run for symbols.Select, known_symbol_domains,
_detect_symbol_domains, select_symbol_map (same readers as below). In-model: codegraph `callers Select`; the Python
symbols by grep cross-checked against Codex's codegraph output (in-model codegraph not run for them).


- `symbols.Select` (codegraph callers): `selectAutoMap` (internal/handler/fork_eval.go:298), `TestSelectIsTheForks`
  (symbols_test.go:166, golden-driven), `TestGetCoverageAuto` (fork_eval_test.go:416,423; computes the expected text
  via Select itself). Other text reader: fork_eval_test.go:342 (HasPrefix "No symbol map resolves for this dataset.",
  unaffected).
- `_detect_symbol_domains` / `detect_symbol_domains` lab-owned readers: harness/wp9_store_goldens.py:216-229
  (monkeypatches `vp.get_symbol_lexicon`, `vp.KnowledgebaseService`, `vp.DocMetadataService`; the new module-level
  `known_symbol_domains` reads the global `get_symbol_lexicon` at call time, so the patch still reaches it);
  harness/probe_harness.py:266 and wp9_store_goldens.py:375 stub it (`lambda kb_ids: None`). Vendored callers that run in
  the lab: dialog_service.py:1521 (answer worker via canonical_answer.py async_chat), evaluation_api.py:325,
  graphrag index.py:1734, visual_graph_harvest.py:82. No lab code references the inner `_known` or `known`.
- `known_symbol_domains`: no lab-owned reader (grep over internal/, vision_sidecar/*.py, harness/, web/src).
- `select_symbol_map`: only harness/wp9_store_goldens.py:233 (golden generator).
- Probe worker (canonical_probe.py:33-35, :159): uses only `_expand_query_with_symbols` from vision_pipeline
  (unchanged) and `get_symbol_lexicon().known_domains` from symbol_lexicon (unchanged).

## Q1 completeness

VERDICT: PASS. Old text "name the dataset after a map" remains only in dated audits and in the register's RC-237 (a)
description (production_bug_register.md:4308-4310), which is a defect record, not a pin. No web string, Go test or
other golden pins it. Line refs: fork_eval_copy.py :242-255/:258-266 match coverage_api.py (verified with grep -n).
Lab comments citing vendored vision_pipeline.py line numbers (answer_stub.py:129, w2a_step0.py:85,
test_answer_stub.py:99, COVERAGE.md:44) were already off at c92f9312c; pre-existing, not a regression; test_w2a_step0
call-site frames are synthetic inputs.

## Q2 Go Select text

VERDICT: PASS. symbols.go:158-159 concatenates to exactly corpus_coverage.py:78-80
("...symbol_domain or apply a 'domain' meta field. Available maps: " + repr(sorted)). reprList uses pyvalue.Repr;
golden cells cover 3 maps, 1 map, empty list and repr escapes (backslash, apostrophe -> double quotes, non-ASCII).
Multiple-candidates text unchanged.

## Q3 test_vendor vs manifest

VERDICT: PASS. All 4 entries: manifest commit 1a9bd566..., sha256 and bytes equal to the files on disk (python check);
PER_FILE_COMMITS carries the same (commit, sha256); vision_pipeline moved from RC224_COMMIT to RC233_COMMIT;
source_head stays 22bb64331; none has lab_change. Fork log 22bb64331..1a9bd5660 (coverage_api, corpus_coverage) and
3aad236e8..1a9bd5660 (vision_pipeline) contain only 1a9bd5660.

## Q4 vision_pipeline change

VERDICT: PASS (no lab behaviour change on a reachable path). get_symbol_lexicon is @lru_cache(maxsize=1)
(symbol_lexicon.py:1128), so the per-call read costs nothing after the first load; per-file load errors were and are
caught inside it. Only delta: if the lexicon load itself raises AND no KB row resolves in step 1, the exception is now
caught by step 2's try (warning, None) instead of propagating. With any resolvable KB the step-1 call still raises
as before. The probe does not call detection.

### Q1 addendum (coverage_api.py beyond the two copied functions)

AST diff c92f9312c -> HEAD of vendored coverage_api.py: removed none; changed `get_coverage`, `start_coverage`; added
CONFIG_UNREADABLE, READ_FAILURE, COVERAGE_READ_SLOTS, _COVERAGE_READ_SLOTS, _auto_resolution, _classify_auto,
_coverage_access, _job_answer, _offloop, _read_dataset_row, _read_error, _resolve_auto, _settle_read, _spawn_read.
Lab cuts/pins from coverage_api: _symbol_map_dirs, _available_symbol_maps (fork_eval_copy, probe_harness:329,
test_canonical_probe:364), _probe_concept + _run_coverage_job (wp9_store_goldens.py:339), _retrieve (probe_harness),
COVERAGE_TOP_K/MAX_QUERIES/COVERED_RANK (test_canonical_probe:235-237). None is in the changed set. Recomputed the 5
REVIEWED AST-segment sha256s with plain python3 -B: all 5 equal the pinned digests.
Fork commit 1a9bd5660 touches 13 paths; the 4 vendored-tree paths are all at 1a9bd5660 in the manifest; the rest are
fork docs, scripts/verify_vision_rebase.sh and web/ (lab web is its own; the lab hook landed in 554587c6a).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | docs/develop/production_bug_register.md:4323, :4336-4337 | RC-237 says "Production status: open ((a) and (b))" and "Lab (a): open ... lands after prod's commit through a vendor bump and golden regeneration"; prod committed 1a9bd5660 and this commit is that bump. | Update the RC-237 entry (prod status: fixed in 1a9bd5660 / invariant 254; Lab (a): fixed in 58b1afa06, deploy state when known); the lab session is the register's writer. | VERIFIED |
| F2 | Info (pre-existing, unreachable) | internal/forkeval/symbols/symbols.go:155-159 | Duplicate `available` entries render twice in Go; Python's dict keys cannot. The route's `available` is `sorted(_available_symbol_maps())` dict keys (canonical_probe.py:74), so no duplicate reaches Select. | None required. | VERIFIED |

F1 record: UNIT register; VERDICT FAIL (doc-only); REASON stale status text; EVIDENCE register lines above vs
`git show --stat 58b1afa06`; SCOPE production_bug_register.md RC-237 entry only.

## Verified clean

- Q1-Q4 above. vision_pipeline: only the `known_symbol_domains` lift; `known` / `_known` have no lab reader;
  wp9_store_goldens.py's `vp.get_symbol_lexicon` patch still reaches the module-level function. Codex fault
  injection confirms the F4 delta (no KB row read + lexicon raises -> logged, None), and notes the following query
  expansion would hit the lexicon again, so a persistent lexicon fault still fails the turn: no reachable lab change.
- Register :5100 cites prod `coverage_api.py:124-131` as of 2026-11-10 (ragflow_p1), not the vendored layout.
- Pre-existing, not regressions: lab comments citing vendored vision_pipeline.py line numbers were already off at
  c92f9312c.
- `git status --short` after Codex: no tracked change; untracked `.codegraph/`, `.serena/` and this review dir.

## Tests touched

Commit: test_vendor.py (RC233_COMMIT, 4 PER_FILE_COMMITS), test_canonical_probe.py (docstring only),
wp9_store_goldens.json (4 select reason cells), vendored test_coverage_rc233_237.py (new, fork pins). Go tests
unchanged; TestSelectIsTheForks reads the regenerated golden. Reviewer ran no suite (Codex: 6 targeted Python checks
passed; its Go build stopped at missing liboffice_oxide.a in the sandbox).

## Verdict

SHIP WITH FIXES: code and vendored set are correct; F1 is a register status update (doc-only), F2 needs nothing.
