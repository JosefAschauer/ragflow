# Review r1: S3c slice 1 (gateway grammar, commit 112055ef4)

Reviewer: codex gpt-6-astra (profile: default), plus an in-model pass by the codex-code-reviewer agent; every
finding below was checked against `git show 112055ef4`. Scope: that commit only. Working-tree slice-2 edits
(`gateway.go`, `gateway_test.go`, `registry.go`, `shapes.go` S25 comment, `QUERY.md`) appeared during the review
from a concurrent session (mtimes 19:29-19:30, Codex ran `-s read-only`) and are out of scope.

## Impact checked

CodeGraph CLI `callers` in `/home/jo/rf/ragflow_go-s3c` (both reviewers):

| Symbol | Callers |
|---|---|
| `parseFilter` | `checkFilter`, `checkVisualGraphFilter` |
| `checkFilter` | `checkHybrid`, `checkDenseOnly`, `checkMaxSim`, `checkVisionSparse`, `checkScroll` |
| `filterMatchKeys` | `checkScroll` |
| `checkVisualGraphFilter` | `checkScroll` |
| `checkScroll` | `serveScroll` (`gateway.go:420`), test `shapeOf` (`gateway_test.go:501`) |
| `sameKeys` | `checkFilter`, `checkVisualGraphFilter` |
| `limitValue` | `checkLimit`, `sparseQuery`, `checkPointID`, `offsetKey`, `checkFilter`, `checkScroll` |
| `matchValueClause` | `parseFilter`, `filterMatchKeys`, `checkMetaFilter` (own reader, unchanged) |
| `sectionPagesLeaf`, `continuationLeaf` | not resolved by CodeGraph; source: only `checkScroll` |

No method values or callbacks among them. `serveScroll` passes `documents=true` for every text shape
(`gateway.go:486`), so S29/S30 answers go through `checkPoints` with the document check.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `internal/forkquery/section_test.go` (P14/P18 cells); `shapes.go:258` | No pin bites S30's value `page_num_int` requirement. Every P14 case keeps a page clause (or turns it into a list, which re-dispatches to S29), and P18's S16 body is also refused by its `artifact_group_kind`/`compile_kwd` exclusions. `s3c_impl.md` calls P18 "defence in depth like P16", but that holds only for the S16 body: for the input cell "P6 body minus its page clause" `valueRequired page_num_int` is the only guard, so M18a (drop it) survives the whole suite and would admit a whole-document scroll of one document (still kb/doc scoped, so a grammar widening, not a scope leak). | Add a P14 case: P6 with the `page_num_int` clause dropped → `filter`; confirm M18a kills it; correct the P18 note in `s3c_impl.md`. | VERIFIED (read every case in `TestSectionFilterRefusals` and `TestValueClausesStayRefusedOnEarlierShapes`; mutant not executed) |
| 2 | Low | `internal/forkquery/section_test.go` ("P14 page as list") | The case does not reach S30's typing: `setAny` turns the value page into a match-any, `checkScroll` dispatches it to `sectionPagesLeaf` (`shapes.go:822`), which refuses it for the missing `artifact_group_kind`/`compile_kwd` exclusions. Assertion (`filter`) matches the design cell, but the case name overstates what it pins. | Rename or add a comment stating the refusal comes from the S29 leaf; no code change. | VERIFIED |

No defect in the code under review.

## Verified clean

- Every pre-existing leaf (`textSearchLeaf`, `documentScrollLeaf`, `visionSearchLeaf`, `hydrationLeaf`, `groupLeaf`)
  has `valueRequired` nil, so `sameKeys(values, nil, nil)` (`shapes.go:315`) refuses any scalar clause with
  `filter`, before the any/empty sets and before any scope check: same code as before the commit (where
  `parseFilter` refused the clause). `checkVisualGraphFilter` refuses `len(values) != 0` (`shapes.go:380`).
- Refusal order: `parseFilter` duplicate → value set → any set → empty set → must_not → kb scope → doc scope → id /
  page typing (`shapes.go:310-365`). P20 pins value-before-kb.
- Dispatch of crafted mixes (`shapes.go:804-828`): value `doc_id` + any `id` → hydration/group leaf, refused;
  value `page_num_int` without value `doc_id` → `documentScrollLeaf`, refused; value + any `doc_id` → duplicate,
  refused; value `visual_graph_kwd` → not the S24 branch, refused by whichever leaf it lands on; vision and doc-meta
  collections are settled before the value cases (P21).
- Cross-kind duplicate change: before the commit a key could be both match-any and is_empty in `parseFilter`, but
  no leaf's any set intersects its empty set and S24 admits no empties, so every such body was already refused.
  Codex scanned 1,145 recorded filters: no duplicate key in any. No recorded shape affected.
- Typing: value `doc_id` → one-element list on the existing doc branch (`stringList` non-empty string, or
  `RefusalDocScope` under a restriction); `page_num_int` as list non-empty and as value one item, both via
  `limitValue` (`ParseUint` on the JSON number text: strings, booleans, fractions, negatives, exponents refused).
- Fixture loader: SHA-256 checked on the verbatim body before substitution; within each of the 11 bodies the
  recorded ids map to distinct test ids (Codex check), the many-to-one map (two KBs → KB1, four docs → D1/D2) never
  merges two ids of one body, and the 36-char offset UUID cannot collide with the 32-hex ids. Substitution changes
  only string values, not clause structure.
- Pins P1-P13, P15, P17, P19-P24 match their design cells; P16 and P18 survivals are recorded in `s3c_impl.md`.
- Docs: `registry.go` package doc and `vision_sidecar/QUERY.md` shape list agree with the code.

## Tests touched

`internal/forkquery/section_test.go` (new), `internal/forkquery/testdata/answer_requests.json` (new). Not re-run
by the reviewers (Codex's commit-overlay run was blocked by Docker socket permission in its sandbox); the
invoker's run (`ok forkquery`, `labdata`, `route`, `worker`) and mutation table in `s3c_impl.md` are the evidence.

## Verdict

SHIP WITH FIXES (test-only: finding 1 adds one pin; finding 2 is a naming note). Both are pins, not regressions;
the grammar change itself is clean.
