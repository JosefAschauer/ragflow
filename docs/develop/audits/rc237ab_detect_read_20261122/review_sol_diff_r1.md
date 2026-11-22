Reviewer: codex gpt-6.2-sol (profile: default)

Scope: git -C /home/jo/rf/ragflow_go-rc237ab diff bdb5c48f2..e772073cc (one commit, 9 files, +258/-31). Codex ran read-only (Codex CLI 0.171.0) and exited 0. The tracked tree is unchanged afterwards. New untracked files: `.serena/` (Serena project files written at 09:43, during the run) and `docs/develop/audits/rc237ab_detect_read_20261122/{mutants.py,verification.md}`. Codex ran in a read-only sandbox, so the audit files are presumably the invoker's.

## Impact checked
CodeGraph was initialized. Codex used `codegraph callers/impact/callees`, Serena, and a search of the `e772073cc` tree that ignores build tags. I re-checked the results with grep.
- `symbols.Detect`: the only production binding is `startForkEval` (internal/server/api/fork_eval.go:95-97), plus the closure in `TestDetectIsTheForks` and `TestDetectJoinsReadErrors`. It reads `KBReader.ParserConfig` and `DocMetaReader.DomainValues`.
- `symbols.DomainFunc` / `ForkEvalHandler.Detect` (internal/handler/fork_eval.go:83):
  - Writers: `startForkEval`, `newEvalEnv`, and the handler tests (all updated).
  - Readers: `selectAutoMap` at :291, and the conversion `jobs.DomainDetector(h.Detect)` at internal/server/api/fork_eval.go:106.
  - `TestStartForkEval` only checks it for nil (fork_retrieval_wiring_test.go:108).
- `jobs.DomainDetector` / `Deps.Domains`:
  - Writers: `startForkEval` and `newHarness` (updated).
  - Reader: `Runner.evaluation` at runner.go:651 only.
- `selectAutoMap`: callers are `StartCoverage` (:258, discards `transient`) and `autoCoverageMap` (:387, uses it). Named-map paths bypass it.
- `forkEvalKBs.ParserConfig`: its signature is unchanged. Callers are `Detect` through `KBReader`, and S4.
- `ErrConfigUnreadable`: the only producer is internal/server/api/fork_eval.go:50. The only classifier is `selectAutoMap` at :293.
- `detecting` / `detectFailing`: test helpers, used by `newEvalEnv`, `TestStartCoverage`, `TestGetCoverageAuto`, and H1-H5.
- No missed caller in the `ee`, `integration`, `e2e` or `manual` files of this tree. The downstream enterprise repository was not checked.

## Findings
| # | UNIT | VERDICT | Severity | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| 1 | Adapter + R2/R3 Auto text (design point 2) | FIX | Low | `RefuseProfile` from `ParserConfigs` is not only "not a JSON object". The same refusal fires for any `loadsColumn` failure on a profiled row: invalid UTF-8 (`errColumnUTF8`), a lone surrogate (`SurrogateRefuse`), nesting deeper than 256 (`ErrJSONDepth`), or a syntax error. A valid deeply nested object therefore gets the answer "it is not a JSON object". Terminal handling is still correct, because every one of these causes is deterministic. Only the diagnosis text and the sentinel's message or comment are wrong. S4 pins only "[1]" and "not json". | internal/forkquery/route/datasets.go:22-27; internal/forkquery/route/pyvalue.go:34-39 (UTF-8, depth 256, SurrogateRefuse); internal/pyvalue/json.go:201-203 (ErrJSONDepth); internal/forkeval/symbols/symbols.go:31-33,39 | Change the `ConfigUnreadable` text and the `ErrConfigUnreadable` message/comment to "cannot be parsed as a JSON object" or similar (the text was proposed to prod as shared, so tell prod too). Optionally add one S4 cell for a decoder-rejected config, for example invalid UTF-8 or depth > 256. Do not touch the classification. | VERIFIED |
| 2 | Comments (question 5) | FIX | Low | Two doc comments still describe the contract as it was before the change. (a) The `GetCoverage` doc lists Auto's answers as Select's reason, the probe refusal, or not-ready. It leaves out `ReadFailure` with `auto_ready` false and the terminal `ConfigUnreadable`. (b) The `useCorpusCoverage` JSDoc says the hook polls "while the run is running or Auto's map list is not ready yet". It also polls on a transient detection read failure. The diff widened only the field comment at :49-50. | internal/handler/fork_eval.go:302-309; web/src/pages/dataset/corpus-gaps/use-corpus-coverage.ts:62-64 (the poll condition at :77-80 is `auto_ready === false`) | Change those two comments only. | VERIFIED |

No other findings.

## Verified clean
- Question 1, design r2:
  - Points 1, 3 and 7: Detect's domains are computed as before, `errors.Join` collects every failed read, the signatures are updated, and the runner discards the error with the cited comment. The comment matches vision_sidecar/vendor/api/apps/restful_apis/evaluation_api.py:325, `symbol_domains = detect_symbol_domains([kb.id])`.
  - Point 2: wrap and texts as designed (wording issue in F1).
  - Point 4: `ErrConfigUnreadable` is checked before any other error, so a permanent cause wins over a joined transient one.
  - Points 5 and 6: R2 answers 102 with no run, and R3 sets `auto_ready` false only when transient, without `RefreshAsync`.
  - Point 8: the field comment is widened.
- Question 2: no missed callers (see Impact checked).
- Question 3, the wrap and the classification:
  - The module is on go 1.27, so a format with two `%w` verbs is valid, and `errors.Is` matches both the sentinel and the original refusal.
  - `RefusalCode` checks only the error returned by `ParserConfigs`. Store errors, nil rows and rows without the profile return before that point.
  - `ParserConfigs` refuses only `RefuseProfile`, and its `!Profile` branch cannot be reached from the adapter. No other path produces the sentinel.
  - `KnowledgebaseByID` and `DomainValues` errors stay transient, which is correct.
- Question 4, the pins:
  - S1: the `readFails` set matches the golden cells exactly. Of the 13 cells, only "kb read fails, meta resolves" and "kb missing, meta fails" run a failing reader. "kb configured, meta never read" never runs one.
  - S2 asserts both causes. S3 asserts music, the KB error and 0 meta reads.
  - S4 asserts the sentinel for malformed and non-object configs, and its absence for a store error and a valid config.
  - H1 and H2: 102 with `ReadFailure` and zero starts, while `music` is available from `fakeEvalMaps`.
  - H3 and H4: `countingMaps` with `filled` set to true makes `Cached()` return `evalSymbolMaps()`, so the path reaches `selectAutoMap`. Zero refreshes is therefore a real assertion. H4's stored music run is withheld.
  - H5: both the plain sentinel and the sentinel joined with a transient error. R3 answers without `auto_ready` (len 2).
  - J1: legs carry ["tcm"] on error.

## Tests touched
internal/forkeval/symbols/symbols_test.go (S1-S3), internal/server/api/fork_eval_kbs_test.go (new, S4), internal/handler/fork_eval_test.go (H1-H5, helpers), internal/forkeval/jobs/runner_test.go (J1, harness.detect, world.legs). The reviewer ran no tests. The pass and mutant results are the invoker's.

## Verdict
SHIP WITH FIXES: two Low fixes, both to texts and comments only (F1, F2). No logic changes are needed.
