# Gate F slice F-a — review (commit 5c3027b6a, 2026-10-08)

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-verified against the code by the Claude reviewer
agent, which also added findings. Codex rollout `rollout-2026-10-08T13-32-36-01a11bb7-3e4d-7f23-aa96-2af82360e008`
(model field `gpt-6.1-sol`). Its stdout file was overwritten by a concurrent Codex review of `d75e37fde`, so this
review's Codex answer was recovered from that rollout. `git status` was the same before and after: Codex changed no
files.

Scope: `git show 5c3027b6a` (`vision_sidecar/harness/gen_fork_settings_golden.py`, `testdata/fork_settings_corpus.json`,
`testdata/fork_settings_golden.json`, `test_fork_settings_golden.py`) against plan v2 + v2.1 + v2.2 + v2.3,
`fork_settings_map.md` and the vendored fork sources (manifest-verified).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `harness/gen_fork_settings_golden.py:301-304` | `validate_document_update_fields` (and `validate_immutable_fields`, `validate_document_name`, `validate_chunk_method`, `validation_utils.py:1412-1431`) is cut, but plan v2 F2 lists it as a Go port pinned by this golden. Failure: a Go port that accepts `chunk_method: ""` or switches a VISUAL/AURAL/`.pptx`/`.eml` document off its fixed parser passes every golden assertion. | Extract the helpers (pure given `doc.type`, `doc.name`, the immutable fields and a duplicate-name fixture) and record `(message, code)` per case. | VERIFIED |
| 2 | Medium | `harness/gen_fork_settings_golden.py:327-328` | The `trigger_enrichment_backfill_on_config_change` stub records the call only, and drops the pure decision (`document_service.py:1868-1871`: the change test on the 3 keys, then the DONE gate) that F2 lists as a port ("enrichment-override backfill decision"). Failure: a Go port that re-enriches on every PATCH passes. | Split it like `update_parser_config`: keep the comparison, make the refetched row (`run`) a fixture, and record whether `_maybe_queue_artifact_enrichment` would be called. | VERIFIED |
| 3 | Medium | `harness/gen_fork_settings_golden.py:996-1001`, `DEVIATIONS` at `:58-74` | Fork finding (a) is confirmed (see §Fork findings), but the case is not marked as a deviation, and `DEVIATIONS` has no ID for it. F-c equality therefore makes Go reproduce the bug, and the lab can mark a fix only with a free-text note. The UI case `enrichment override dialog, reset to inherit` (`:961-963`) runs on `snap`, which has none of the 3 keys, so it tests nothing. | Register a candidate ID (e.g. F-SET-12) in `DEVIATIONS` and in `../fork_defects_for_production.md`, and mark both cases. Run the UI reset case over a stored config that holds the overrides. Operator decision: should the lab persist the reset? | VERIFIED |
| 4 | Medium | fork `document_service.py:1427-1428`; callers `dataset_api_service.py:216-220`, `document_api.py:1365`; `fork_settings_map.md:59` | Fork finding (b) is confirmed, and its reach is wider than the report says. On the PATCH path the written config is the merged config, which keeps a truthy stored `raptor` (`ParserConfig` refuses `raptor: null`), so the deletion fires there only through `update_chunk_method` defaults. Two other callers trigger it routinely. `_propagate_vision_settings_to_unparsed_documents` writes `changed`, a subset of `VISION_PARSER_CONFIG_KEYS` that never contains `raptor`, so every vision-settings change on a dataset deletes the stored `raptor` of each unparsed document it touches. `update_metadata_config` writes `{"metadata": ...}`, which deletes it too. The map says "never deletes a key except an empty `raptor`", which is wrong. The golden does not pin propagation, although plan v2 F5 step 3 ports it. | Correct `fork_settings_map.md:59`, enter the defect with these two call sites, and add golden cases for `_propagate_vision_settings_to_unparsed_documents` (the `wanted`/`changed` rule, pure given a document-list fixture). Decide whether the Go `update_parser_config` merge port mirrors the deletion, and record the decision. | VERIFIED |
| 5 | Medium | coverage (plan v2 F2/F5, v2.2 "Top-level ext") | Other port oracles F-c needs are missing: the dataset vision guards (enable-flip and model-change refusals, `dataset_api_service.py:632-` after the merge block, pure given `kb.chunk_num`); the `auto_metadata_config` → `parser_config.metadata/enable_metadata` mapping and the top-level `ext` merge order (`dataset_api_service.py:584-607`), which the v2.2 overlay rule ("applied in the fork's order") depends on; `apply_kb` (`document_api.py:1639-1646`). | Extract these as further blocks (`stmt_with_test`) with fixtures, or record in the plan which slice provides their oracle. | VERIFIED (absence) |
| 6 | Low | `harness/gen_fork_settings_golden.py:539-542` | `Helper.case` records every `Exception` as "the fork's own exception", including the harness's `NameError` (a vendored helper that starts using a module-level name the stubs lack) and the `ImportError` raised by `_import` (`:144-147`). After a re-vendor, regeneration would silently store a harness failure as fork behaviour. All 8 exceptions recorded today are genuine (`KeyError 'audio'`/`'general'`, `AttributeError` on `parent_child: null`). | Re-raise `NameError` and harness `ImportError` from `case()` (or allow only the exception types each case expects). | VERIFIED |
| 7 | Low | `harness/gen_fork_settings_golden.py:1015-1016` | `stored config empty, chunk_method with empty parser_config` is marked F-SET-1, but with stored `{}` the lab rule (v2.2: add only the default keys the stored config lacks) gives the fork's result exactly. The mark excludes a case where Go must equal the fork. More generally, deviation cases record only the fork output and no lab-expected output, so F-c has no oracle for the F-SET-1/10/11 lab rules. | Mark F-SET-1 only when the fork output differs from the lab rule (compute the lab result in the generator), and add a `lab_output` (or `lab_exception`) to every deviation case. | VERIFIED |
| 8 | Low | `harness/gen_fork_settings_golden.py:1009`, `:944` | Some inputs cannot reach these helpers in the fork. `chunk_method: "resume"` is not in `UpdateDocumentReq`'s allow-list (`validation_utils.py:716-718`), so the PATCH `switch to resume (F-SET-1)` case is refused at validation; `"Naive"` and `parser_config {"a": 1}` (`extra="forbid"`, `strict=True`, `validation_utils.py:349-352`) likewise. The golden presents them as route behaviour. | Tag cases the fork's validator refuses (`validated: false`, cross-checked in F-b), or move them to helper-only cases. | VERIFIED |
| 9 | Low | `harness/gen_fork_settings_golden.py:288-300` | Drift check: each block is located by its condition text. The two flag lines before the config block are asserted adjacent; the config block and the reparse block are not. A statement inserted between them by a re-vendor (e.g. a new config-dependent write or refusal) is never run, and the segment hashes do not change. `validation_utils.py` (chunk-method allow-list, `ParserConfig` strictness, which decide reachability and the `{}`-is-truthy rule) is not in `header.sources`, so changes to it trigger no regeneration. | Assert that the statement after the config block is the reparse block (comments and blank lines are not statements), or record the full route body hash. Add `api/utils/validation_utils.py` to the digested sources. | VERIFIED |
| 10 | Low | golden exception entries (`str`) | Exception `str` values are CPython messages (`"'NoneType' object has no attribute 'get'"`). A Go port cannot match them byte for byte. | State in the golden header (or the F-c test) that Go asserts the exception's presence and class (KeyError → named "unknown method" error), not `str`. | VERIFIED |

## Fork findings reported by the implementer

- (a) Enrichment reset never persisted: VERIFIED. `document_api.py:331-353`: the reset keys are popped from
  `merged_parser_config` only. `DocumentService.update_parser_config` (`document_service.py:1409-1429`) re-reads the
  row, and its `dfs_update` only adds and overwrites, so the stored keys survive. The docstring
  (`document_service.py:1836-1840`) and the route comment (`document_api.py:333-337`) both claim deletion. Consequence:
  `trigger_enrichment_backfill_on_config_change` sees a change against `old_parser_config`, refetches the persisted
  row and makes its queue decision on the stale override. A document that opted out and is then "reset to inherit"
  stays opted out. Golden case `enrichment reset keys` shows `stored_after` keeping all reset keys.
- (b) `update_parser_config` deletes the stored `raptor` when the written config has no truthy `raptor`: VERIFIED
  (`document_service.py:1427-1428`; golden cases at `gen_fork_settings_golden.py:764-767`). Wider reach in finding 4.

## Verified clean

- Spans are verbatim: every `header.extracted` range starts at the `def`/assignment line (decorators fall outside
  `lineno`; `@classmethod` is re-applied in the stub, `@DB.connection_context()` is recorded as a cut). The executed
  text is `textwrap.dedent` of whole source lines. The 7-statement unpack of `update_parser_config` and the exact-text
  `cut()` asserts fail generation on any vendored change to the cut statements.
- Cuts change only I/O. `update_parser_config`: the stub hands the pure part a deep copy of the stored row per call
  (`:321-325`), the fork's re-read semantics, including the `if not config: return` early exit. `update_chunk_method`
  runs whole; its order (reset before the defaults write; no write when the reset refuses) is preserved.
  PATCH order: normaliser on the raw body → (validation, F-b) → config block → reparse block. The cut route parts
  (null-name check, ownership, meta_fields, rename, file-type check, `enabled`, response) do not touch
  `parser_config`.
- `update_doc_req` modelling: `parser_config` is a truthy object when the body carries a dict (pydantic v2
  `BaseModel` defines no `__bool__`/`__len__`), and `ext` is the body's dict (`ParserConfig.ext: dict` does not
  transform it). The merge uses the raw `req["parser_config"]`, as the fork does.
- The claim "`chunk_method` with `parser_config {}` writes no defaults": VERIFIED for a non-empty stored config (the
  merged config is truthy, `document_api_service.py:102` skips the defaults). For stored `{}`, defaults are written, and
  the golden records that case separately.
- Stubs: `PRODUCTION_ENV` replaces the process env (with an `env={}` case); `LLMType.CHAT = "chat"` equals the
  vendored `StrEnum` value; `TenantService` and model lookups are fixtures and `calls` records them; the reset
  refusal is a fixture. `_graphrag_effective_limits` cut is documented, not text-asserted (the function runs whole,
  so nothing is removed).
- Dataset path input: the update route dumps with `exclude_unset=True` (`dataset_api.py:302`), so feeding the
  partial body is faithful, with one caveat: the fork's field validators (`RaptorConfig.normalize_legacy_fields`,
  the `compilation_template_group_id` before-validator, `table_column_roles` vectorize→indexing) transform the dump.
  The helper note discloses this. On today's UI bodies the legacy-raptor case gives the same result either way.
- Corpus: shape leaves are type tokens only (test-enforced); `metadata.properties` and `table_column_roles` keys are
  replaced by `<keyN>`; UI bodies are synthetic (model ids `vis-model@inst@Provider`, `"<raptor prompt text>"`). No
  production values, names, ids or metadata keys were found. Present by design: per-shape document counts, parser ids,
  the pinned deployment env (plan F12). Coverage: 22 KB and 66 document shapes (11,229 documents), plus 10 UI bodies.
  The synthetic fill uses one value per type, so value branches (vision on, parent-child on, Docling, explicit OCR)
  are driven only by the hand-written cases.
- Deviation marks: F-SET-1 is derived from an observed `get_parser_config` call (test-pinned both ways), F-SET-10 from
  a write recorded before the refusal, F-SET-11 from the `KeyError`. F-SET-5 is mirrored by the lab, so it correctly
  has no deviation mark. Exceptions: finding 7.
- Determinism: output is `sort_keys`, sets are sorted, and no recorded value depends on set iteration. 12/12 tests
  pass on Python 3.10.12 and 3.12 on this host (the generator test regenerates byte-identically under
  `PYTHONHASHSEED` 0 and 1). Other Python versions are not verified. `ANNOTATIONS` is hard-coded as `0x1000000`
  (equal to `__future__.annotations.compiler_flag` on 3.7-3.13); `__future__.annotations.compiler_flag` would be
  safer.

## Drift-check recommendation

Keep the whole-file digests (committed tier, cheap, conservative) as the trigger to regenerate. The per-piece
`sha256` in `header.extracted` already show which ports a re-vendor touches; record them in the Go test too, so that a
regenerated golden names the ports to re-check. Close the two gaps in finding 9 (block adjacency; `validation_utils.py`
not digested).

## Tests touched

`vision_sidecar/test_fork_settings_golden.py` (new, 12 tests: 9 on the committed golden, 3 generator tests incl. a
mutation pin on `deep_merge` and the manifest gate). Run: `python3 -B -m unittest test_fork_settings_golden` (3.10,
3.12): OK. The pins do not cover findings 6 and 9.

## Verdict

**SHIP WITH FIXES.** The artifact is a faithful recording of the vendored helpers, and nothing in it is wrong as a
record of the fork. Before F-c starts: finding 3 (the reset deviation and its operator decision) and findings 1, 2,
4 and 5 (missing oracles for ports the plan already lists). Findings 6-10 are small generator and test hardening
changes.
