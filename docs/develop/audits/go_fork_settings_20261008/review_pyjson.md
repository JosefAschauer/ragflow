# Review: pyvalue repr/json.loads consolidation (026e0af3d)

Reviewer: codex gpt-6.1-sol (profile: default), every claim re-verified in-model; plus in-model probes
against production's CPython 3.13.11 (Unicode 15.1.0), read-only.
Scope: `git diff 026e0af3d~1 026e0af3d` (23 files). Codex output: `/tmp/ragflow-go-codex-review-pyjson-7640e619.out`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `internal/pyvalue/json.go:75-79`, `:114-116`, `:340-343`, `:381-383` | `SurrogateRefuse` refuses any text that *decodes* a lone surrogate anywhere, not (as the doc says) a text whose *resulting value* holds one: a surrogate in a value or key later dropped by a duplicate key (`{"a": "\ud800", "a": ""}`) is refused while json.loads returns a surrogate-free dict. Probe: 202 of 50,075 fuzz texts differ from CPython, all of exactly this class; route bodies like `{"question":"\ud800","question":"x"}` get `RefuseBody` where the fork answers. Pre-existing (the old route parser failed eagerly at the escape), named over-refusal, not a regression. | Either correct the doc comment ("a text whose strings decode a lone surrogate, even one a later duplicate key discards") or decide on the final value (walk the result for surrogate 3-byte forms, cheap) and pin `{"a":"\ud800","a":""}`. | VERIFIED (code; CPython probe) — mine |
| 2 | Low | `internal/pyvalue/json.go:339-347` with `route/route.go:354`, `:625-629`, `pyjson.go:94-120` | Raw bytes are now copied unchanged; on the route's DB-column sites (parser_config, model/instance extra) nothing checks UTF-8 any more. Two distinct invalid-byte keys (`{"\xff":1,"\xfe":2}`) stay distinct, `encodePyString` maps both to `�`, `frameEncodable` admits it, and the worker's frame decoder (`canonical_query.py:77-81`, `object_pairs_hook=_pairs` from `canonical.py:76-82`, applied to every nested object) raises `duplicate_json_key` (before: merged silently). Raw surrogate bytes (`ED A0 80`) in such a column are now refused (`RefuseProfile`/`RefuseModelConfig`; before: three U+FFFD), a fourth route change the commit message does not record. Reachability: needs non-UTF-8 bytes in a utf8mb4 column (strict MySQL rejects invalid bytes; the fork's driver would raise UnicodeDecodeError on such a row). Bodies and access tokens stay `utf8.Valid`-gated; route output and frames go through range-decoding encoders / `json.Marshal`, so no invalid byte reaches the wire. | Gate the DB-column `JSONLoads` sites with `utf8.ValidString` (refuse by the site's existing code, as `decodeBody`/`loadsAccessToken` do), and record the raw-surrogate refusal in the commit/ledger note. | VERIFIED mechanism; reachability SUSPECTED (Codex finding 1, re-verified) |
| 3 | Low | `docs/develop/audits/go_query_seam_20261008/review_q1d1.md:41`, `docs/develop/audits/go_vision_points_20261007/slice1_notes.md:55` | Both records still say CPython's json.loads limit is "~1000"/"Python recursion limit"; production decodes 9998 nested lists and raises RecursionError at 9999 (probe measured the main thread of `python -I -c`; the "fresh thread" wording in `json.go:88-92` was not re-measured). Code comments (`json.go:88-92`, `visionunits.go:109-111`) are already correct. Depth 256/900 stay conservative named/counted divergences: record, do not fix. | Correct the two records to 9998 (the agent's planned correction). | VERIFIED (probe) |
| 4 | Low | `internal/service/document/document_dataset_update.go:660-666`, `:669` (`pyRepr`); also `internal/service/agent.go:2814` (`pythonHistoryRepr`), `internal/service/dataset/helpers.go:442` (`pythonStringListRepr`), `internal/syncer/connector/rest_api.go:1785` (`pyJSONDumps`) | Python repr/json approximations survive outside this commit's scope. Verified wrong case: `pythonFloatRepr(1e16)` = `10000000000000000.0`, CPython `1e+16` (progress validation message, :409); `pyRepr`'s str case only backslash-escapes `'` (no quote choice, no `\`/control escapes). The other three not audited for correctness. `document_dataset_update.go` is upstream-owned (author euvre), pre-existing; "no copy left" holds for route/forkindex/common only. | Follow-up, not this commit: route upstream copies through `pyvalue.FloatRepr`/`StrRepr` only if the lab owns that surface (rebase cost). | VERIFIED (Codex finding 2, re-verified; graded out of scope) |

## Verified clean

- **Recorded route change (a)** JSON error wins over a lone surrogate, **(b)** truncated `\u` after a high surrogate is
  a JSON error: match CPython 3.13.11 (`_json.c` scanstring; probe cases `["\ud800", 1, ]`, `"\ud800\u"`,
  `"\ud800\u12"`, `"\ud800\uzzzz"` all identical). Pinned in `json_test.go` and `route_test.go` (BadRequest).
- **(c)** raw bytes copied: identical to the old decode/re-encode for valid UTF-8; body and token paths are
  `utf8.Valid`-gated (Go rejects surrogate encodings too). See finding 2 for DB columns.
- **StrRepr**: equal to CPython `repr(chr(i))` for all 1,114,112 code points incl. surrogates (byte-identical dump).
- **FloatRepr**: equal to CPython `repr(float)` for 350,029 doubles (200k random bit patterns incl. NaN payloads,
  subnormals, 1e16/1e15/1e-4/1e-5 thresholds, -0.0, ±inf).
- **JSONLoads + Repr/Str/Truthy (SurrogatePass)**: identical to CPython on all 50,075 hand-written and fuzzed texts
  (duplicate keys: first position, last value; NaN/Infinity; 4300/4301 digits; 1e400; control chars; escapes).
- Old/new equivalence per caller: route (`pyStr`/`pyRepr`/`truthy`/`object` → `pyvalue.*`), forkindex
  (`hasNonSpace` → `Strip(text) == ""`: surrogate/invalid bytes are non-space either way; depth 900 unchanged;
  surrogatepass hashing of ids unchanged), common (old float/str repr equal on valid UTF-8; inputs are
  `encoding/json`-decoded). `models.go:333` syntax-error-only swallow keeps the q1d1 fix semantics.
- Exported surface: `Dict` (+methods), `Surrogates`, four errors, `JSONLoads`, `StrRepr`, `FloatRepr`, `Truthy`,
  `Str`, `Repr` — all used outside the package (`Dict.Has` route.go:301/305/367/448, `Dict.Pop` route.go:694, `Keys`/`Len` models.go/decode.go). No route/forkindex/common copy left (grep).

## Tests touched

`bash builder-test.sh ./internal/pyvalue/ ./internal/forkquery/route/ ./internal/ingestion/forkindex/ ./internal/common/... -count=1`:
all ok. Probe harness (scratchpad overlay test + CPython dump, not in the tree) for the equalities above.

## Verdict

SHIP WITH FIXES — no regression; findings 1-3 are Low (doc/record corrections or an optional UTF-8 gate), 4 is out of scope.
