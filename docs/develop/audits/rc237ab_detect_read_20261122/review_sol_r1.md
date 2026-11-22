Reviewer: codex gpt-6.2-sol (profile: default)

Target: docs/develop/audits/rc237ab_detect_read_20261122/design.md (design r1, RC-237 (a)/(b) lab side). Codex exit 0, tree unchanged (git status shows only pre-existing untracked dirs). Every Codex finding below re-verified against source by the agent; findings F4-F6 were added by the agent.

## Impact checked
| Symbol | Tool | Callers / readers |
|---|---|---|
| symbols.Detect | codegraph callers (Codex + agent) | startForkEval (internal/server/api/fork_eval.go:89-90), TestDetectIsTheForks (symbols_test.go:102) |
| symbols.DomainFunc / ForkEvalHandler.Detect field | codegraph + grep for literal binds (field/method values; Serena not run, so this is a recorded gap) | runtime reader: selectAutoMap (internal/handler/fork_eval.go:288). Test binds: handler/fork_eval_test.go:339,409,416,425,433,577; nil check at server/api/fork_retrieval_wiring_test.go:108 |
| jobs.DomainDetector / Deps.Domains | codegraph (Codex) + grep | runtime reader: Runner.evaluation (runner.go:650), once per run. Test fake: runner_test.go:213 |
| selectAutoMap | codegraph callers (Codex) | StartCoverage (R2, :258), autoCoverageMap (R3, :376) |
| StartCoverage / GetCoverage / autoCoverageMap | codegraph (Codex) | router.go:371 POST/GET. Named symbol_map skips Detect |
| symbols.Select | codegraph (Codex) | runtime: selectAutoMap only; plus TestSelectIsTheForks |
| Other domain producers | grep SymbolDomains | none outside the runner. Chat legs are built in the sidecar (route.go:179 only reads them) |
Answer to Q1: the consumer enumeration is complete (C1-C4).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium | internal/server/api/fork_eval.go:44-47; internal/forkquery/route/datasets.go:22-27; design.md:39,47,57 | A permanent error is classed as transient. forkEvalKBs.ParserConfig forwards route.ParserConfigs' refused(RefuseProfile) for a stored parser_config that is not a JSON object. The design maps every Detect error to auto_ready:false, so R3 Auto polls every 3 s, with a DB read each time, for as long as the page is open. R2 tells the user "Try again" for something that never heals. | Separate the deterministic config refusal (errors.Is on the route refusal) and answer it terminally (auto_error without auto_ready, with its own text). Keep auto_ready:false for real read errors. Add a pin for that cell. | VERIFIED |
| F2 | Low | design.md:69-71 | H1 does not fix R2's fake domains. With nil domains, a mutant that ignores the error answers Select's 102 and starts no run. H1 then kills that mutant only through the exact text, not through "no run started", and it never exercises R2's wrong-map half of (b). | For R2 and R3 each, use two fixtures: error with nil domains, and error with one domain that matches an available map. For R3, seed a run under that map and assert the full transient answer and zero RefreshAsync. Give "no RefreshAsync" its own named mutant (it has none today). | VERIFIED |
| F3 | Low | design.md:66-68; vision_sidecar/testdata/wp9_store_goldens.json (detect cells) | S3 says "every golden cell → error nil". Two golden cells inject read failures ("kb read fails, meta resolves", "kb missing, meta fails"). The cell that must pin nil is "kb configured, meta never read": the meta fixture fails but is never read. S1/S2 also cannot tell an errors.Join from "last error wins". | Assert domain parity on all cells, and expect an error exactly when a failing reader actually ran. Add one cell where both reads fail, with errors.Is matching both causes, and one two-KB cell (one KB read fails, the other configured, meta unread) for the "any dataset read" clause. | VERIFIED |
| F4 | Low | design.md:72 | J1's mutant ("runner fails the run") is code that nobody writes. The plausible regression is the runner dropping domains on error (domains=nil). | J1: fake returns an error plus non-nil domains, and asserts that legs.SymbolDomains equals them. | VERIFIED |
| F5 | Low | design.md:86 | The verification command leaves out ./internal/server/api/..., although the signature change edits fork_eval.go:89-90 and fork_retrieval_wiring_test.go lives there. | Add ./internal/server/api/... to the build.sh --test scope. | VERIFIED |
| F6 | Low (observation) | design.md:40; vision_sidecar/vendor/api/apps/restful_apis/evaluation_api.py:325 | C3's justification cites dialog_service. The closer fork precedent is the fork's own evaluation runner, which calls detect_symbol_domains([kb.id]) once and uses whatever it returns. C3 is sound. | Cite evaluation_api.py:325 in the comment and the record. | VERIFIED |

Observation, no fix needed: during a live run, a transient R3 read failure answers status none for one poll. index.tsx:142-152 then enables Run and switches the Auto label to "Auto (dataset)" until the next poll. Polling continues because auto_ready is false, so the run reappears on recovery. This is cosmetic and transient.

## Verified clean
- Q2: the domains are computed unchanged and the Select text is deferred, so every Detect/Select golden cell stays green. TestDetectIsTheForks only needs `got, _ :=` plus the F3 error assertions. The error-first check in selectAutoMap closes both halves of (b): the wrong map from meta after a KB failure (H3), and the zero reason after a meta failure. R2 refuses before Jobs.StartCoverage. R3 answers before readRuns.
- Q3: R3 should not call RefreshAsync. Maps are cached on this branch (fork_eval.go:370-376), and a refresh fetches maps, not the dataset rows or meta. The web stops polling once detection recovers and the run is terminal. The exception is F1 (a permanent refusal polls forever). A persistent DB outage also polls indefinitely, which is correct for a transient cause. A missing dataset reads as found=false with nil error (route/store.go:139-145) and is not an error path. A missing meta collection answers empty (qdrant/docengine.go:1020-1023).
- Q4: C3 is sound and matches the fork's evaluation runner (F6).
- C4: Detect is not called for a named map.

## Tests touched
None run, per the brief. Fixtures that need the new signature: symbols_test.go:102, handler/fork_eval_test.go (6 binds), jobs/runner_test.go:213.

## Verdict
SHIP WITH FIXES. F1 is a design change: classify the config refusal as terminal. F2-F5 are pin-table and verification-scope fixes. F6 is wording.
