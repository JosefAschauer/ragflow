# Review — Gate F slice F-c (commit 230cc23c1, internal/forksettings)

Reviewer: codex gpt-6.1-sol (profile: default), each claim re-verified by the reviewer agent (code read, Go probe on a
scratch copy of the committed package, Python probe on production's interpreter, read-only).
Codex raw output: /tmp/ragflow-go-codex-review-fc-7640e619.out (Codex verdict: SHIP WITH FIXES). Codex ran no
tests (Docker socket denied in its sandbox); every test run below is the reviewer's. `git status --short` after the
Codex run equals the pre-run status (tree unchanged). Golden used for tests: working-tree `vision_sidecar/testdata/fork_settings_golden.json` (SV-b-modified;
its 52 piece hashes and 674 cases equal HEAD's, case tally identical).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| C1 | Low (Codex: Medium) | internal/forksettings/pyvalue.go:224-227, graphrag.go:116-121 | `pyInt` stops at int64; Python's int() is unbounded and GraphragConfig has no upper bound (`validation_utils.py:419-424`, `ge=0` only). Probe: `entity_extract_max_completion_tokens = 9223372036854775808`, context 8192: fork `{configured: 9223372036854775808, mode: manual, effective: 6512}`, Go `{configured: 4096, effective: 4096}`. Read-only GET diagnostics, absurd values; recorded as a limit in f_c_report deviation 1 | big.Int-backed int() for `_nonnegative_int`/`_positive_int` (saturate the arithmetic) or refuse the value by name instead of silently using the legacy default | VERIFIED (both sides probed); FIXED: big.Int int(), json.Number answers, Python's float overflow (f_c_report fix round; golden + X16-X19, X22, X24) |
| C2 | Low (Codex: Medium) | internal/forksettings/pyvalue.go:276-279, graphrag.go:101 | int() rejects Unicode decimal digits (`int("１２") == 12` in Python). Reachable through the lab Env setting and unvalidated string values (stored configs, `parser_config.ext`), not through validated fields. Recorded limit | Map `unicode.Nd` digits to their value (Nd ranges are blocks of ten) before ParseInt | VERIFIED; FIXED: Nd digits + 4300-digit limit (f_c_report fix round; golden + X20, X21) |
| C3a | Low (Codex: Medium) | internal/forksettings/document.go:87; same class at normalise.go:152 | `strings.ToLower` is simple case mapping; Python's `str.lower` is full mapping (U+0130 -> `i` + U+0307, Final_Sigma). Rename `old.gif` -> `new.GİF`: fork refuses (101, extension changed), Go admits (probe: nil refusal). `UpdateDocumentReq.name` is a free string, so f_c_report deviation 8's "unreachable" is wrong. Outcome is a name the fork would refuse, no store effect | A `pyLower` (U+0130 and Final_Sigma) for the call sites; correct deviation 8 | VERIFIED (Go + Python probes); FIXED: pyLower at every str.lower site, deviation 8 corrected (fix round; golden + X02, X04-X07) |
| C3b | Medium | internal/forksettings/dataset.go:176 | Same lowercasing in `visionQuantization` yields a store step the fork never runs: `parser_config.ext.vision_quantization = "İNT8"` (ext is flattened without re-validation, plan v2.1) on a vision dataset gives Go `Quantization: int8` (probe) while the fork computes `none == none`, no action (probe). F-f would re-quantize the per-dataset collection while every reader of the stored value (`vision_quantization()` in the sidecar) sees `none`, against plan v2 F4 ("the record always equals what the collection holds") | `pyLower` here (same helper as C3a), plus a golden case | VERIFIED (Go + Python probes); FIXED: pyLower + golden vision-guard case `İNT8` (fix round; X03) |
| C4 | Low (Codex: Medium) | internal/forksettings/dataset.go:273-283 | The ErrType/ErrNotObject early returns drop write errors already collected in `failed`; the caller still gets a non-nil error (transaction aborts), only the earlier cause is lost (`errors.Is(err, E)` false, probed) | `return errors.Join(append(failed, err)...)` at both returns | VERIFIED; FIXED: errors.Join at both returns (fix round; X08, X09) |
| C5 | Low | internal/forksettings/parser_config.go:238-245 | Key collisions after remapping are order-dependent in Go (probe: `{"b":1}` or `{"b":2}`), Python's later key wins. No fork caller can collide: every caller uses the default map over `Knowledgebase.to_dict()`, which has no `chunk_count`/`document_count`/`chunk_method`/`embedding_model` column | Unexport, or iterate sorted with "target key wins"; not blocking | VERIFIED (unreachable today); FIXED: deterministic, target key wins, stays exported for F-e (fix round; X14) |
| R1 | Medium | internal/forksettings/document.go:31, :365 | `docsNamed func(name string) []string` cannot report a failed duplicate-name query. The F-e implementation can only return nil (duplicate check passes, rename proceeds) or panic; the fork's `DocumentService.query` raising aborts the PATCH before any write | `func(string) ([]string, error)`, returned by ValidateDocumentUpdateFields/PlanDocumentPatch | VERIFIED; FIXED: DocsNamed returns an error (fix round; X01) |
| R2 | Low | internal/forksettings/document.go:482-489 | `ApplyKB`'s `dataset func() (any, bool)` turns a failed dataset read into `ErrDatasetNotFound` ("Can't find this dataset!"); the fork surfaces the DB exception | Add an error return | VERIFIED; FIXED: error return (fix round; X15) |
| R3 | Low | internal/forksettings/parser_config.go:330-339 | Inconsistent handling of a non-object stored config: the F-SET-1 DefaultsFor branch answers `(defaults, true, nil)` (probe: `ApplyConfigWrite(nil, {DefaultsFor: naive})` -> written) while the merge branch (:343-345) answers ErrType for the same value, and the fork raises TypeError on both. A nil stored config usually means a missing/corrupt row the caller should see | Answer ErrType in the DefaultsFor branch too (or document why defaults are the intended recovery) | VERIFIED; FIXED: ErrType in the DefaultsFor branch (fix round; X10) |
| R4 | Low | internal/forksettings/forksettings.go:39, parser_config.go:126-128 | ErrAudioDefaults says "send a parser_config with it", but GetParserConfig refuses `audio` with a parser_config too (golden case `get_parser_config / audio, with config`; create always calls it, `knowledgebase_service.py:500`) | Drop the hint from the sentinel; add it only on the paths where a parser_config avoids the call | VERIFIED; FIXED: hint only on the chunk-method switches (fix round; X11, X12) |
| R5 | Low | internal/forksettings/document.go:321-336 | Execute's F-SET-10 precheck covers the config steps only. In the fork's PATCH order the meta_fields write and the rename (`document_api.py:301-312`) precede the config block, so unless F-e calls CheckReset before them a refused PATCH still writes metadata/name, against the golden's F-SET-10 text ("writes nothing"). Not stated in the API | Document it on DocumentPlan/Execute, or expose the precheck so F-e runs it before meta_fields/rename | VERIFIED; FIXED: DocumentPlan.Precheck exported, route contract documented (fix round; X13) |
| R6 | Low | internal/forksettings/*.go (exports); forksettings.go:52-67 | Exported surface beyond need (AGENTS.md): `PlanChunkMethodUpdate` (update_chunk_method's only caller is the PATCH, already PlanDocumentPatch; used only by golden_test), `EnrichmentKeysOf` (golden_test only), `MetadataConfigWrite` (route refused on fork datasets until the metadata gate, v2.3 V22-2), inner pieces exported only for the in-package test (DeepMerge, FlattenParserConfigExt, MergeParserConfig, MergeDocumentParserConfig, ValidateDocumentUpdateFields, ApplyEnrichmentOverrideReset, TemplateGroupIDs/NormalizeTemplateGroupIDs/TemplateGroupIDsChanged, NormalizeOCRConfig, DocumentOCROverrideChanged, VisionSettingsWanted). `Code*` duplicate `common.CodeExceptionError/ArgumentError/DataError` (`internal/common/error_code.go:27-29`), `Task*` duplicate `entity.TaskStatus*` (`internal/entity/dataset.go:97+`) | Unexport the test-only helpers; reuse common/entity constants | VERIFIED; FIXED: test-only helpers unexported, common.ErrorCode / entity.TaskStatus reused (fix round; X23) |

Rejected during verification:
- (reviewer candidate) Turn2JSONSchema's `properties` lose the metadata list order in a Go map. REJECTED: the fork's
  responses go through Quart `jsonify` with `DefaultJSONProvider.sort_keys = True` (probed; no override in `api/`),
  so the fork's document list is key-sorted too.

## Deviations in f_c_report.md

1. Value model: acceptable; the int64 and ASCII-digit limits are C1/C2 (Low, fix cheap). `pyStr` refusing float64
   is fine (no float64 enters the ports).
2. Lab rules only: acceptable (plan).
3. Side effects as callbacks/plan steps: acceptable, except the callbacks without an error return (R1, R2).
4. Errors returned: acceptable and the safer direction, but a behaviour change an operator will notice — a failed
   listing or document write in the fork is logged and the dataset config is saved anyway; with propagation inside the
   config transaction (plan v2 F5) the lab aborts the whole dataset update. F-f should name that refusal. C4 is the
   lost-cause detail.
5. Vision guard intent: acceptable; the order lives in the plan-type comment and the test runner (harness note).
6. G-N2: acceptable; the translated "no change" pin is F-e's.
7. Separate Turn2JSONSchema: acceptable (different contract from `common.Turn2JSONSchema`).
8. Unreachable inputs: wrong for the lower-casing item (C3a/C3b); the other items are unreachable as stated.

## Golden harness soundness

- `TestGoldenCases` calls the real ports for all 27 helpers (runner/helper sets checked both ways); numbers compare as
  tokens; lab cases assert `lab_output`/`lab_exception` including `calls`/`stored_after`. Exceptions compare by class
  only and fork-side `calls` before an exception are not compared (only for lab_exception).
- `TestGoldenPiecesMatchThePorts` binds each piece hash to a descriptive string, not to code: a Go port can drift
  inside the corpus' blind spots (C1-C3, C5 inputs are not in it) while both tests stay green. The vendored-source
  drift itself is caught by F-a's sidecar drift test, not by this Go test.
- `runVisionGuard` builds the store-step calls (per-dataset then legacy, the `hasattr` flag) in the test from
  `VisionGuardPlan`; the order is a comment on the plan type, so F-f's implementation is not bound by this golden.

## Verified clean

GetParserConfig (defaults, env, parent_child incl. None/[]/"" -> error, `{}` -> no delimiter); DeepMerge (the fork
aliases custom's sub-objects and `_merge_parser_config` pops `raptor.ext` aliases out of `kb.parser_config` in place;
traced every later reader — vision keys only — so the Go copy semantics are not observable); FlattenParserConfigExt,
MergeParserConfig; ApplyDatasetExt (order, ext wins); DatasetParserConfigBlock; PlanVisionGuard (messages, tuple
compare, quantization only when old vision); DatasetChunkMethodBlock; propagation filters (None vs missing previous,
`progress or 0`, failed docs included, change-only); ApplyConfigWrite F-SET-12/13; MergeDocumentParserConfig (`ext`
stays a key); ValidateDocumentUpdateFields (isclose, PurePosixPath suffix, `$` before final newline, AttributeError
message); EnrichmentBackfill (`str(run)`, `priority or 0`, swallow-all); ApplyKB in place (the fork hands the mutated
row to `DocumentService.run`); Turn2JSONSchema; resolve_graphrag_limits constants and arithmetic;
NormalizeLegacyRaptorConfig (idempotent, so F-b's DocumentBody being normalised already is harmless); template-group
and OCR normalisers. PlanDocumentPatch reads update_doc_req's attributes from the raw body: equivalent because `Base`
is `strict=True` (no coercion) and `ParserConfig.ext` is a plain dict. Lab fixes F-SET-1/10/11/12/13 match plan
v2.2/v2.3; F-SET-8/9 are caller contracts as the plan assigns them to F-e/F-f; no other silent lab change found.

## Tests touched

`builder-test.sh ./internal/forksettings/... -count=1` -> ok forksettings 0.191s, ok forksettings/validate 0.240s
(working-tree golden). Scratch probe: committed non-test files copied to the scratchpad, `go test -run TestProbe`
(stdlib only) for C1, C3, C4, C5, R3, R4. Python probes on `ragflow_test` (read-only, no network).

## Verdict

SHIP WITH FIXES — no Critical/High. Gates: R1 changes callback signatures F-e builds on, so it lands before F-e
starts; C3b lands before F-f implements the quantization store step; C3a, C4, R3, R4, R5 before F-e/F-f wire the
ports; C1, C2, C5, R2, R6 may trail. Correct f_c_report deviation 8 with C3.
