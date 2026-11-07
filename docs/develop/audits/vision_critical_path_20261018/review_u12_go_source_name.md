# Review: U12 Go source-name validation (commit dbe750665)

Reviewer: codex gpt-6-astra (profile: default). Every claim below was checked by the
in-model reviewer against the code; it adds a differential test of its own.
Scope: `git show dbe750665` in /home/jo/rf/ragflow_go-u12go (branch fix/u12-go-source-name).

## Impact checked

- The CodeGraph index is older than the commit. `codegraph callers sourceName` returns only the S3
  connector methods (internal/syncer/connector/s3.go:278/388, s3_compatible.go:252), and
  `visioncanonical.sourceName` is not in the index. `ValidateRequest` is listed at validate.go:90,
  but the code is now at :114. The chains below come from reading the code.
- `sourceName` (validate.go:24): its only caller is ValidateRequest (validate.go:137). The tests in
  source_name_test.go also call it.
- `ValidateRequest` (validate.go:114): production chain is Call (caller.go:43) <- ProcessSidecar.Canonical
  (forkrun/sidecar.go:154) <- Runner.canonicalRange (runner.go:378, called at runner.go:342). The test
  callers are validate_test.go, caller_test.go, failure_test.go, roundtrip_manual_test.go and
  forkrun/runner_test.go:75.
- How the name gets from the document row to each request: docName (runner.go:764) -> src.Name (runner.go:264,
  enrichment.go:784, enrich.go:153) -> planRecords "name" (runner.go:713) / planRequest Source
  (runner.go:726) -> forkTask "name": src.Name (runner.go:738), so task["name"] == r.Source.Name at
  validate.go:149.
- Python counterpart: check_source_name (vision_sidecar/canonical.py:173) runs from read_source
  (canonical.py:186, used by canonical/plan/index modes) and from canonical_admit.py:76.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| - | - | - | No defects found | - | - |

Low, not a defect: the golden admits a leading space but has no trailing-space, NBSP, DEL (0x7f)
or `\r` case. Those are the exact cases where the old identifier() and the new rule differ. Adding
`"a.pdf "`, `"a .pdf"`, `"a\u007fb.pdf"` (admit) and `"a\rb.pdf"` (refuse) would pin the dropped
constraints on both sides. This is optional.

## Units

UNIT: Q1 parity of sourceName with check_source_name
VERDICT: PASS
REASON: Both sides count the bound in UTF-8 bytes (Go len(s) on a decoded, valid-UTF-8 string;
Python len(name.encode("utf-8"))). Both test each code point for < 32: Go ranges over runes,
Python uses ord(c). Neither refuses 0x7f, C1 controls, U+2028, NBSP or leading/trailing spaces.
Both reject `\`. Go's strings.Split and Python's str.split split '/' the same way, and both refuse
empty, `.` and `..` segments. The constraints the old identifier() call added are gone on purpose:
- TrimSpace: dropping it matches Python, which admits spaces.
- `\r\n`: still refused by the < 32 test.
- MaxIdentifierBytes: production sets 255 (forkrun/sidecar.go:54), the same as maxSourceNameBytes.
Inputs a JSON decode could turn into something else never reach sourceName: inspectJSON
(json.go:15-16) refuses invalid UTF-8 and lone surrogate escapes (validUnicodeEscapes,
json.go:33-66) before json.Unmarshal. A lone surrogate would otherwise give U+FFFD in Go and a
UnicodeEncodeError in Python.
EVIDENCE:
- Differential test: 200,088 strings compared with 0 differences (36,004 admitted). The alphabet was
  a / . \ NUL 0x01 \t \r \n space 0x7f 0x85 U+00A0 U+2028 U+3000 ä U+1D11E U+FFFD 0x1f, at lengths
  0-10, plus boundary lengths 240-261 with 2- and 4-byte tails and a folder prefix. Script:
  /tmp/claude-1000/-home-jo-rf-ragflow-go/a65a56b5-e316-4d81-b4ca-23edb48eaddb/scratchpad/diff/
  (gen.py, py.py, main.go).
- validate.go:24-39, canonical.py:173-180.
- Codex ran the Python shared-golden test (unittest
  test_canonical.BoundaryTests.test_source_name_admits_folder_segments), which passed.
SCOPE: none.

UNIT: Q2 other Go refusals or rewrites of a '/' name on the plan, index, enrich and admit paths
VERDICT: PASS
REASON: No Go site refuses a '/' in the name, rewrites it, or builds a path from it:
- docName passes the row's name through unchanged.
- CallPlan (plan.go:121) checks the request id and scope only.
- validVisionFields (index.go:224) only requires Source.Name != "". The ErrRequest checks at
  index.go:186-192 and chunkIDs at :281 look at the schema, request id, scope, collection and chunk ids.
- validEnrichRequest (enrich.go:155-168, ErrRequest at :129) does not look at the name. Its
  object-key identifier checks apply to the dataset's image keys, which are not built from the name.
- admit.go ErrRequest sites (122-164) and checkVerdict (243) check frame size, scope and doc_id only.
- forkindex: the '/' checks at gateway.go:381 and visiongateway.go:57 apply to collection names.
- SourceBytes (forkrun/store.go:116-131) reads by SourceAddress (location), not by name.
- The only Go filepath use with a name is in enrich_test.go, a test.
On the Python side, plan and canonical read the source through read_source, which now admits the
name. Admit uses check_source_name on the row. The in-memory store get (canonical.py:256) compares
fnm with source.name exactly, so it works for any name. Expected outcome: 1d68adfb gets past the
canonical step. Plan and admission already passed for it live.
Not verified: a live re-run of 1d68adfb and the fork parser's own handling of a '/' filename
(only the `.pdf` suffix is checked, canonical.py:160).
EVIDENCE: runner.go:264/713/738/764, enrichment.go:784, plan.go:121, index.go:186-192/224, enrich.go:129/155-168,
admit.go:122-164/243, forkindex/gateway.go:381, forkindex/visiongateway.go:57.
SCOPE: none.

UNIT: Q3 name-sensitive result validation
VERDICT: PASS
REASON: ValidateResult (validate.go:168-270), checkScope, checkImages and delimiterChild read id,
content_with_weight, doc_id, kb_id, generation, img_id, display_img_id, mom and mom_with_weight.
None of them reads a name. No Go file under visioncanonical or forkrun reads `docnm`.
EVIDENCE: validate.go:253-264 and 299-360. A grep for `docnm` in internal/visioncanonical and
internal/ingestion/forkrun found nothing.
SCOPE: none.

## Verified clean

- vendor_tool.py verify walks only vision_sidecar/vendor (vendor_tool.py:329, 156). The new
  vision_sidecar/testdata/source_name_cases.json is outside the manifest, so the vendor gate is
  unaffected.
- Codex left the tree unchanged: `git status` shows only untracked .codegraph/ and .serena/, which
  are tool state.

## Tests touched

- internal/visioncanonical/source_name_test.go (new). Both tests read the shared golden. The
  request-level test fails if `"source.pdf"` is not replaced, because the task name would then differ.
- vision_sidecar/test_canonical.py now reads the same golden.
- Go tests: the invoker's run passed and the invoker's mutation was killed. This reviewer did not
  re-run them, and Codex could not run them in its sandbox because the native deps were missing.

## Verdict

SHIP
