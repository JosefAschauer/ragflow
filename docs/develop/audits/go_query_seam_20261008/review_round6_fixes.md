# Review — 22dd8faf9 (round-6 review fixes)

Reviewer: codex gpt-6.1-sol (profile: default), every claim re-verified in-model against the code and the fork source.
Scope: `git diff 29873dd96 22dd8faf9` (26 files). Fixes checked against `review_round6.md` A1-A10, B1-B3.
Codex output: `/tmp/claude-1000/-home-jo-rf-ragflow-go/7640e619-4c36-492c-8672-7660fe70647e/scratchpad/codex-r6/codex.out`
(exit 0; `git status --short` afterwards: only the pre-existing untracked `.codegraph/`, `.serena/`).
No Go test or build was run (read-only review); no production container was touched.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R1 | Medium | `internal/service/document/document_dataset_update.go:476` (`validateMetaFields(req.metaFieldsInput())`), `:564-570` (`UnmarshalJSON`), `:291` (`replaceDocumentMetadata(ctx, documentID, req.MetaFields)`) | Validation now reads the last raw `meta_fields` text (`r.inputs`, a `map[string]json.RawMessage`, exact key, last occurrence wins) while persistence still writes `req.MetaFields`, which encoding/json builds by *merging* every object it matches to the field (it reuses an existing map and matches keys case-insensitively). | `{"meta_fields":{"bad":{"n":1}},"meta_fields":{"ok":"y"}}` (or `{"meta_fields":{"ok":"y"},"META_FIELDS":{"bad":{"n":1}}}`): `metaFieldsInput()` validates `{"ok":"y"}` and passes; `req.MetaFields` is `{"bad":{"n":1},"ok":"y"}` and goes to `SetDocumentMetadata` -> engine. Before this commit `validateMetaFields(req.MetaFields)` refused it; the fork's json.loads keeps only the last `meta_fields` (and pydantic ignores `META_FIELDS`), so it stores `{"ok":"y"}`. A validation bypass this commit introduced. | Make validation and persistence read one value: in `UnmarshalJSON`, when `inputs["meta_fields"]` exists, reset `r.MetaFields` and decode it from that raw text (json.loads' last-wins, exact key), so the validated and the stored dict are the same; pin a duplicate-key and a case-alias body. | VERIFIED (Codex #1; mechanism from encoding/json's documented map reuse and case-insensitive field match, persistence call read at `:291`). |
| R2 | Low | `internal/service/agent.go:2790-2797` (`userInputPyValue`, float64 case) | Every integral float64 becomes a `*big.Int`, with no bound. Every float64 with abs >= 2^53 is integral, so large float values print as long digit strings, and `-0.0` prints `0`. | Dict query `{"n": 6.02e23}`: was `{"n":6.02e+23}` (encoding/json, matching Python's `6.02e+23`), now `{"n": 602000000000000027262976}`; `[1e300]` -> 301 digits; `[3.0, -0.0]` -> `[3, 0]` where the fork prints `[3.0, -0.0]`. An integer literal above 2^53 cannot print its own digits from a float64 either (`12345678901234567890` -> `12345678901234567168`), so the unbounded conversion is never right above 2^53. L34 discloses `3.0`/`1e16` but not the large-float digit expansion or `-0.0`. | Real fix: decode the agent input with `UseNumber` (or keep its raw JSON) so int vs float is exact, as the document path now does. Cheap stopgap: convert only for abs < 2^53 and not `-0.0` (`math.Signbit`) — this stops the new regression only; below 2^53 a float64 `3.0` and an int `3` stay indistinguishable, so L34's integral-float limitation remains. Pin `6.02e23`, `-0.0`, `1e300`; correct L34. | VERIFIED (Codex #2, extended in-model: 2^53 bound, `-0.0`, pre-commit dict output). |
| R3 | Low | `docs/develop/go_lab_rebase_prompt.md:1439-1441` (L33) | "so the password file survives a power loss once the superuser row exists" overstates the guarantee: the row commits before the file is written, so a power loss between the commit and the directory sync still loses the file (the documented recovery applies). "and its parent when the write created it" is also narrower than it reads: only the immediate parent is synced when `MkdirAll` created more than one level. | Operator reading L33 assumes no crash window after commit; there is one. | Reword: durable once the directory sync has returned; the commit-to-sync window remains (recovery as documented). | VERIFIED (Codex #3; `bootstrap.go:144` stat of `dir` only, `:170-177`). |
| R4 | Low | `internal/syncer/connector/rest_api.go:1343-1354` (`convertRestAPITypedValue` `date` branch); `docs/develop/go_lab_rebase_prompt.md:1513-1523` (L34 re-key note) | The commit changes more synced text than L34's re-key list records, and one change is unpinned. (a) A `date`-hinted JSON null inside a list addressed by `[*]` or `[n]` (e.g. `dates[*]` = `[null]`, `dates[0]` = `null`; a plain null field is skipped by `_extract_field_values` on both sides and never reaches the hint) was `"None"` (non-nil: an id `rest_api:None`, a `None` content part, a metadata value), now nil as the fork's `str(v) if v is not None else None` -> the id falls back to the item hash; no test covers any `date` hint (removing the new `if value == nil { return nil }` fails nothing). (b) A `string`/`date`-hinted list or dict value was `restAPIStableText` (single quotes, `\'` escapes, `restAPIFloatText`), now Python repr — L34 says "every list or dict id (was json.dumps…)", wrong for hinted ones. (c) A `string`-hinted null list item (same `[*]`/`[n]` precondition) in a content/metadata field was `"None"`, now `""` (`"x, None"` -> `"x, "`), not listed under the content-fingerprint changes. | An operator auditing re-keyed REST documents from L34 misses date-hinted null ids, hinted composite ids and hinted-null content re-ingests. All are fork-parity corrections (not regressions); only the record and the pin are short. | Extend L34's list with (a)-(c); add a `date`-hint case (null, unparseable dict, parseable timestamp) to `TestRestAPIItemToDocumentIDsAreTheForks`. | VERIFIED (in-model; pre-commit `convertRestAPITypedValue`/`restAPIValueText` read from 29873dd96; fork `_get_typed_field_value` `rest_api_connector.py:984-1014`). |
| R5 | Low (test strength) | `internal/forkquery/route/models.go:93-95` (`storedKey` depth branch) | The new `ErrJSONDepth` -> `RefuseModelConfig` branch has no pin: deleting it makes deep nesting `keyed=true` and no test fails (`TestStoredColumnNotUTF8` and `TestVisionModelConfig` cover only UTF-8 and surrogates). L30 states the behaviour as pinned by those two tests. | A rebase that drops the branch silently changes a refusal into "keyed". | Add an api_key row nested past `maxJSONDepth` (256) to `TestVisionModelConfig`/`TestStoredColumnNotUTF8`. | VERIFIED (Codex per-fix note A6; tests read). |

## Per-fix verdicts (review_round6.md)

| Fix | Verdict | Evidence |
|---|---|---|
| A1 | CLOSED (record short, R4) | `itemToDocument:1452` hashes `restAPIValueText` = str() of the json.loads value; fork `_item_to_document:883-887` hashes `f"rest_api:{raw_id}"`; `string` hint null -> `""` matches `rest_api_connector.py:990`. Pin `TestRestAPIItemToDocumentIDsAreTheForks` (the str() texts, including the `_strip_html` vector, verified in-model against the fork source; the eight xxh128 digests are the commit's ragflow_test probe, not re-derived here: no xxhash in the local CPython, production exec out of scope). |
| A2 | CLOSED, but R1 | `UnmarshalJSON` keeps raw text, `pyInput` renders json.loads values; `pyRepr` deleted. Pinned int/float spelling and key order. R1 is the side effect. |
| A3 | PARTIAL (R2) | Integer queries now print as ints (pinned); unbounded conversion regresses large floats and `-0.0`. |
| A4 | CLOSED | Both sites carry the fork text (`dataset_api_service.py:845`, `document_api.py:1022`); handler list via `pyvalue.Repr`. Pins read. |
| A5 | CLOSED | `ValidationValue` (128-char cut, code points) at meta_fields, progress, chunk_method, handler type error; chunk_method message uses the unstripped input like the fork's validator (`validation_utils.py:710-720`, no strip). Handler type error still surfaces through the custom `UnmarshalJSON` with `Field` intact (top-level decode adds no context). |
| A6 | CLOSED (R5 pin gap) | UTF-8 gate + `SurrogatePass`; checked at instance-row read in both resolvers; fork `_decode_api_key_config` (`tenant_model_service.py:237-255`) reads only key names and api_key. |
| A7 | CLOSED | `metaFieldScalar` accepts str, int, float, bool (fork `validation_utils.py:742-747`); pinned scalar + list. |
| A8 | CLOSED | `ge=0` before `le=1` and before the immutable guard; `-0.0` passes, `-1e-320` refused; pinned. |
| A9 | CLOSED | `pyvalue.JSONDumps` (`", "`/`": "`, encode_basestring escaping, lone surrogate kept in 3-byte form); fork `add_user_input` (`canvas.py:1002-1005`). Pinned. |
| A10 | CLOSED | `restAPIPyValue` makes integer literals `*big.Int` (`-0` -> `0`); pinned in text and id tests. |
| B1 | CLOSED (doc R3) | Directory (and parent when created) fsynced after rename; failure logged; pinned via `syncBootstrapDir`. |
| B2 | CLOSED | `server.SaveConfig` restores `globalConfig`/`globalViper`; the later cleanup asserts the config pointer. |
| B3 | CLOSED | U+2018 at both Go sites (`admin/service.go:1429`, `service/user.go:167`); no other Go site builds a tenant name; pins read. |

## Verified clean

- `CheckDuplicateIDs`: unique ids and messages in first-occurrence order; the fork's messages follow dict insertion order (`api_utils.py:634-644`), so message order now matches; its `list(set(ids))` is unordered, so first-occurrence ids are a valid choice. The chunk copy's trailing space is gone (fork has none). Both `chunk.go` callers use the shared helper.
- `pyvalue.JSONDumps`/`jsonString`: separators, `NaN`/`Infinity`, `<>&`/U+007F/U+2028/U+2029 raw, control characters `\u00XX`, `\b\f\n\r\t` by name, `/` unescaped — encode_basestring semantics. Default branch (`Repr`) unreachable from current callers.
- REST: items are decoded with `UseNumber` (`rest_api.go:733`), so `restAPIPyValue` sees `json.Number` and distinguishes int from float; `coerceRestAPIToText` = `_coerce_to_text` (json.dumps only for list/dict); `serializeRestAPIMetadataValue` composite branch equivalent to the deleted `pyJSONDumps` except `-0` and surrogates (both now fork-equal). Semantic identifier `str(_extract_field(...))` on the unhinted value, `_strip_html` explains the expected `' \u2028'` text (`<&>` replaced by a space).
- `storedKey` placement: before `ModelByProviderInstanceTypeName` in `providerInstance` and before `extraObject` in `byID` — the row-read position where the fork's driver would raise.
- Handler type error: `pyvalue.Str` of `JSONLoads(raw, 10000, SurrogatePass)`, falling back to the encoding/json kind; cut applied to both.
- `SaveConfig` is exported only because tests in `internal/admin` and `internal/service` need it.

## Tests touched

Read, not executed: `TestRestAPIItemToDocumentIDsAreTheForks`, `TestRestAPIPythonText`, `TestJSONDumpsIsPythonJSONDumps`,
`TestUpdateDatasetDocumentPythonValueMessages`, `TestUpdateDatasetDocumentTypeErrorValueIsPythonStr`,
`TestDocumentListRefusesIDAndIDsWithTheForksText`, `TestDatasetServiceListDatasetsRejectsIDAndIDsTogether`,
`TestAgentHistoryRenderingMatchesPythonShapes`, `TestStoredColumnNotUTF8`, `TestVisionModelConfig`,
`TestBootstrapPasswordFileSyncsItsDirectory`, `TestAdminEnvironmentsListTheSuperuserEmailButNoPassword`,
`TestRegisterNamesTheTenantAsTheForkDoes`, `TestCheckDuplicateIDsKeepsFirstOccurrenceOrder`. Missing pins: R1 (duplicate/aliased
`meta_fields`), R2 (large float, `-0.0`), R4 (`date` hint), R5 (api_key depth).

## Verdict

**SHIP WITH FIXES.** R1 is a validation bypass this commit introduced (crafted duplicate-key body; the stored metadata
then holds a value the fork's validator and the pre-commit Go both refuse) — fix before the next lab ingestion slice relies on
metadata shape. R2-R5 are record/pin fixes. All thirteen round-6 fixes are in place; A3 is partial.
