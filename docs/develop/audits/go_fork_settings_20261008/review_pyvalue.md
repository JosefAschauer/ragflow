# Review — internal/pyvalue (f6bf3f118, aea2b36a0)

Scope: `git diff 2c0f61077 HEAD` (HEAD = aea2b36a0).

Reviewer: codex gpt-6.1-sol (profile: default). The reviewer agent re-verified every Codex claim against the code
and added the findings marked "reviewer".
Codex raw output: /tmp/ragflow-go-codex-review-pyvalue-7640e619.out (exit 0; Codex verdict SHIP, no findings).
`git status --short` after the Codex run equals the pre-run status (only `.codegraph/` and `.serena/`).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | docs/develop/audits/go_fork_settings_20261008/f_c_report.md:268-275 | The "Closed afterwards" record was written in f6bf3f118 and aea2b36a0 did not update it. It lists pyvalue's API without `IsPrintable` and names only `forksettings` and `forkquery/route` as consumers, although `ingestion/forkindex` and `common` (PythonStr) now use the package. It also says the dump probes str.lower, isspace, int() and Final_Sigma, but the dump now records isprintable as well. | Add `IsPrintable`, the two new consumers and the isprintable probe to the paragraph. | reviewer; VERIFIED (file read at HEAD; aea2b36a0 touches no doc) |
| 2 | Low | docs/develop/audits/go_query_seam_20261008/review_fcfix_misc.md:13-14 | Rows A1 and A2 still say "FIXED (uncommitted, 2026-10-10)", but the fix is committed as f6bf3f118. | Replace "uncommitted" with the commit id. | reviewer; VERIFIED |
| 3 | Low | internal/pyvalue/pyvalue.go:43-45; gen.go probe | `IsNumberSpace` is documented and used as the whitespace that float() skips (`forkquery/route/pyvalue.go:596`, `pyFloat`), but the dump probes only int(). float()'s set is not pinned. Production matches today: an exhaustive read-only probe in `ragflow_test` found 0 code points where `float(c+"5"+c)` and `int(c+"5"+c)` disagree, and 0 where float(c) and int(c) of a single character disagree. A later CPython divergence would go unnoticed, though. | Add an assertion to the probe that float()'s skipped whitespace and digits equal int()'s. The dump stays byte-identical. | reviewer; VERIFIED (probe output: `float/int whitespace diffs: [] 0`, `float/int digit diffs: [] 0`). No behaviour defect |
| 4 | Low | internal/ingestion/forkindex/visionunits.go:527 | forkindex's json.loads port still hard-codes `4300` for the integer-digit limit, while this diff moved the route's json.loads number limit (`forkquery/route/pyvalue.go:320`) onto `pyvalue.IntMaxStrDigits`. forkindex already imports pyvalue. One copy of the shared constant is left. | Use `pyvalue.IntMaxStrDigits`. | reviewer; VERIFIED |

Codex claims (all re-verified):

- The dump regenerates byte for byte, and `gen.go` reproduces `unicode151.go`. VERIFIED: the reviewer re-ran `gen.go -probe` against `ragflow_test` (read-only) and `go run gen.go` in a scratch copy. `cmp` reported both files identical.
- Final_Sigma needs only Case_Ignorable and Cased-minus-Case_Ignorable. VERIFIED: the Go `finalSigma` follows CPython 3.13 `handle_capital_sigma`, which skips ignorable characters and then tests Cased. A character in both sets is always skipped. The probe derives both sets from str.lower behaviour and cross-checks the third context (A Σ c).
- All eight exports have consumers. VERIFIED: `Decimal` and `IsNumberSpace` (route), `IntMaxStrDigits` (route), `IsPrintable` (route, forkindex, common), `Lower`, `Strip` and `IsSpace` (forksettings, route, forkindex), `ParseInt` (forksettings, route via pyInt, forkindex).
- forkindex's int() change agrees with the fork. VERIFIED: `vision_sidecar/vendor/rag/svr/task_executor.py:655` calls plain `int(pos[i])`. Production returns ValueError for `int("\x1c5")` and `int("\U00011bf1")`.
- PythonStr dedupe keys are never stored. VERIFIED: they live only in the `seen` map (`internal/common/metadata_utils.go:643-655`).

## Verified clean

- Generator and dump:
  - The probe records exactly what CPython 3.13.11 uses:
    - full lowercase mappings, including U+0130, the only multi-character lowercase (gen.go aborts on any other);
    - str.isspace;
    - int()'s skipped whitespace, which excludes U+001C..U+001F, as CPython's `_PyUnicode_TransformDecimalAndSpaceToASCII` followed by `Py_ISSPACE` does;
    - int() of each character, asserted equal to `unicodedata.decimal`;
    - Case_Ignorable;
    - Cased minus Case_Ignorable;
    - str.isprintable, asserted equal to CPython's category rule.
  - str.strip and re `\s` are str.isspace.
  - repr() uses the same `Py_UNICODE_ISPRINTABLE` test as isprintable.
  - `TestEveryCodePointIsProductionPython` checks every non-surrogate code point against the dump.
  - Six scratch mutants of `pyvalue.go` were all killed: no forward sigma check, `IsNumberSpace` replaced by `IsSpace`, digit limit +1, U+0130 dropped, no backward ignorable skip, `__` allowed.
- Edge cases probed in production (read-only):
  - `int("0"*4300+"1")` and `int("1_"*4300+"1")` raise ValueError; `int("1_"*4299+"1")` succeeds. Leading zeros count toward the limit; underscores do not.
  - `int(" -１")` is -1; `int("-_1")` and `int("²")` raise ValueError.
  - `repr("Ᲊ\U00011bf1\ud800\U000e0001")` escapes all four.
  - `"ΣΑΣ.".lower()` is `σας.`.
- Pin consistency: the lab sidecar interpreter (`/lab-python`, mounted in ragflow-go-app-*) is also CPython 3.13.11 with unicodedata 15.1.0, and `vision_sidecar/README.md` pins 3.13.11. The 15.1 tables therefore match both production and the lab sidecar, whose unit ids forkindex admits.
- forksettings:
  - The strip and isspace set is unchanged: Go's unicode.IsSpace plus U+001C..U+001F gives the same 29 code points.
  - `Lower` and `ParseInt` differ from the old code only on code points assigned after Unicode 15.1 and on U+0295/U+1171E (Final_Sigma). These were the recorded gap.
  - Golden tests pass.
- route:
  - The refusal policy stays on top. `nonASCIIDigit(v)` now runs before the parse, which is equivalent to the old order because an ASCII literal cannot contain a non-ASCII digit.
  - The Final_Sigma change in `pyvalue.Lower` is safe at every call site:
    - `serverErrorResponse` checks for the ASCII substrings "unauthorized" and "401".
    - `Authenticate`'s "bearer " check, `mimetype`, and the `header`/charset matching in `parseOptionsHeader` all compare ASCII. The bearer check and `mimetype` also only see latin1 text, which cannot contain Σ.
    - The `highlight` check compares with true/false.
    - `modelEndpoint`'s host must then match an ASCII-only regex.
    - `visionSparseMode` compares with "off" and builds a set of modes, which is now exactly Python's.
  - A digit added after 15.1 (U+11BF1) now gives convValue for both int and float, as production does.
- forkindex: pyInt behaves as before apart from the two documented fixes (U+001C..U+001F, post-15.1 digits). A lone surrogate in its 3-byte form is still refused: the old `pyRunes` yielded U+D800, and Go's `range` yields U+FFFD, neither of which is a digit or whitespace. `TestExpectedVisionUnitsMatchForkFixture` passes. The unit ids are recomputed to admit points; the sidecar writes the persisted ids. The other two string-path consumers of forkindex pyInt port plain int() too: `gateway.go` `regionPage` (lines 886/897/903/918) ports `_chunk_pages` and `pages[0] if pages else positions[0][0]` (task_executor.py:565-584, 846), and `toc.go:252` `regionPositions` ports `_region_position_int` (task_executor.py:587-599). The int() fix therefore holds at all three sites.
- common PythonStr: repr is injective under both the old and the new printable sets, so dedupe decisions among non-string items do not change. The new behaviour additionally matches Python where a string item equals a container's repr. No keys are persisted.
- Duplicates the commit records as remaining are justified: repr(str), repr(float) and json.loads differ in lone-surrogate handling. The route refuses lone surrogates (`errLoneSurrogate`), forkindex keeps their 3-byte form, and common sees U+FFFD from encoding/json.
- Out of scope, SUSPECTED, not counted: `ingestion/forkrun` (runner.go:647, admit.go:144, chatmodel.go:65) tests emptiness with `strings.TrimSpace`. If the fork code these lines port uses `str.strip()`, the results differ only for strings made entirely of U+001C..U+001F.

## Tests touched

- Added: `internal/pyvalue/pyvalue_test.go` (exhaustive per code point, version-gap probes, digit limit, int/lower/strip tables); `TestPythonIntAndReprOfStr` (forkindex); new cases in `TestPythonForms` (route) and `TestPythonStr` (common).
- Moved from `forksettings/pyvalue_test.go`: the digit-limit, lower and strip tests.
- Run by the reviewer with `builder-test.sh ./internal/pyvalue/ ./internal/forksettings/... ./internal/forkquery/route/ ./internal/ingestion/forkindex/ ./internal/common/... -count=1`: all ok (pyvalue, forksettings, forksettings/validate, forkquery/route, ingestion/forkindex, common), exit 0.

## Verdict

SHIP. The four Low items are record, coverage and constant follow-ups. None changes behaviour.
