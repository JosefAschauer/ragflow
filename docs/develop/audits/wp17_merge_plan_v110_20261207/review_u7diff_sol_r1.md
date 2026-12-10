# U7 diff review r1 (TIER: regular)

Status: DONE. Reviewer: codex gpt-6.2-sol (profile: default), EXIT=0; findings verified by the reviewer agent.

Scope: working-tree diff of /home/jo/rf/ragflow_go-u7 vs HEAD 6df536d038 (24 files, +1060/-0);
`git diff HEAD` is byte-identical (cmp) to /tmp/claude-1000/s/370226453553/scratchpad/u7/u7.diff.

## Lead-side checks (reviewer agent, before Codex)

- Q2 Go file: `git show 8d301ed26^:internal/syncer/connector/dingtalk_ai_table.go | diff - <wt>` = only `422,429d421`
  (the `truncateRunes` func + blank line). Package `truncateRunes` at models.go:165 delegates to
  utility.TruncateRunes (same semantics for max=50). Test file identical to 8d301ed26^ and to prod.
- Locales: upstream 8d301ed26 locale patch `git apply --check` (forward, re-deleting) applies cleanly on the worktree;
  sorted changed-line sets equal. => exact reverse.
- constant/index.tsx: the 5 DingTalk blocks equal upstream's deleted lines; neighbours match (enum before SEAFILE,
  visibility before WEBDAV, card/fields/defaults before GITLAB); W2 after AIRTABLE in BusinessApplications (:174).
- builtin.go:53 after s3_compatible, = upstream's deleted line at its old slot.
- Stubs: `git diff HEAD --stat -- internal/syncer/connector/stub.go web/src/ee-stub internal/syncer/connector/models.go` empty.
- Rebase-prompt numeric cites check (builtin.go:53/:73, stub.go:23, constant :68 :174 :256 :449 :1419 :2774, six tests); the record cite does NOT resolve in the worktree (finding 1).
- Connector at 8d301ed26^ = prod ragflow_p1 file (diff empty), so "byte-identical to production's" holds.
- Test-connection reach: NewConnectorService -> newConnectorRegistry (service/connector.go:143-145) -> RegisterBuiltIns;
  OpenFromConfig at service/connector.go:469, ValidateConnectorSetting at :481. Holds.

## Impact checked

- RegisterBuiltIns (codegraph callers + impact): newConnectorRegistry (internal/service/connector.go:143, via
  NewConnectorService:136), NewSyncer (internal/syncer/syncer.go:58), 15 tests incl. the new pin.
- NewDingTalkAITableConnector (codegraph callers): ValidateConnectorSetting (dingtalk_ai_table.go:101) + 2 tests.
  CodeGraph misses the function-value site builtin.go:53 (codegraph#1820 class); found by grep. Serena not used.
- registerEnterpriseBuiltIns: sole caller RegisterBuiltIns builtin.go:73 (after the lab line). truncateRunes:
  airtable.go:393,403 and dingtalk_ai_table.go:346, single definition models.go:165.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | docs/develop/go_lab_rebase_prompt.md:5019 | Cites `audits/wp17_merge_plan_v110_20261207/inputs/u7/design_u7.md`, absent from the u7 worktree (`ls`: no such dir) and untracked in the main checkout, while u0-u4, u10, u12-u15 records are tracked. | Add inputs/u7/ (design_u7.md) and the review files to the U7 commit. | VERIFIED |
| 2 | Low | docs/develop/go_lab_rebase_prompt.md:5025-5026 | "an `ee` build shows it twice" is inaccurate for the card grid: getCategorizedDataSourceKeys (backend-adapter.ts:11-27) renders each group's sources once (filter on a Set); only the flat getAvailableDataSourceKeys list (backend-adapter.ts:8-9, consumed by the role-integration hook at data-source/index.tsx:85-95) carries the key twice. Codex probe: flat count 2, grouped 1. | Reword: an ee overlay listing the key in eeDataSourceKeys duplicates it in the flat available-key list (role-integration items), not in the category cards; check on the next merge. | VERIFIED |

## Verified clean

- Q1: 24 files = design r2 §2 G1-G4, W1-W4 and §5; no extra hunks. builtin.go:53 after s3_compatible; W2 after AIRTABLE (:173/:174).
- Q2: Go connector = 8d301ed26^ minus truncateRunes + blank line (diff `422,429d421` only); test file verbatim (= prod too);
  locales are the exact reverse (upstream deletion re-applies cleanly with `git apply --check`).
- Q3: Go pins: registry test fails if builtin.go:53 is dropped (OpenFromConfig -> UnsupportedSourceError); host test
  passes https scheme so only the host clause rejects; request-config test fails under `return c.Validate(ctx)` (the
  receiver has a token and a failing transport -> ConnectorValidationError, not MissingCredential). Unit tier, no
  network, no tag needed. Web pin: Codex reproduced all four web mutants red (enum+dependants, operator_id field,
  visibility, category); the "own fields" filter removes only getCommonExtraFields names (constant/index.tsx:612-620,
  3083-3097, non-JIRA path).
- Q4: every numeric file:line cite resolves (see top). Stubs connector/stub.go, models.go and all of web/src/ee-stub: no diff vs HEAD.

## Open items (not defects)

- Design §4 requires the rebase-invariant verifier after the doc amendment; not in the lead's observed results.
- Untracked `.serena/` appeared in /home/jo/rf/ragflow_go-u7 at 21:38 UTC (not present at review start); do not stage it.

## Verdict

APPROVE WITH CHANGES (Codex: SHIP WITH FIXES). Both changes are doc/commit-composition only; no code change needed.
