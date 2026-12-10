# U7 verifier, sol r1 (read-only, 2026-12-10)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app binary 0.176.0, `-s read-only`, exit 0. Raw output:
`/tmp/claude-1000/s/347994560860/scratchpad/codex_u7.out`. Every non-HOLDS row below was re-read against the code by
the wrapper agent (Claude); verdict refinements are marked "wrapper".
Scope: `git diff 6df536d038 a21c3efdb0` (28 files), doc hunks `go_lab_rebase_prompt.md:5019-5037`, `:5195-5196`, and
the L-text ranges named in the brief. Tree after the run: only ` M AGENTS.md`, untracked `.codegraph/` `.serena/`;
`.serena/project.yml` md5 26876eb1f0c84ef9a0595b7e492d5eee (unchanged).

## Impact checked

| Symbol | Tool | Callers / callees found |
|---|---|---|
| `RegisterBuiltIns` | CodeGraph callers/callees/impact | callers `newConnectorRegistry`, `NewSyncer` (+ tests); calls `registerBuiltIn` x N, then `registerEnterpriseBuiltIns` (`builtin.go:73`, stub `connector/stub.go:23`) |
| `NewDingTalkAITableConnector` | CodeGraph callers/node + `/usr/bin/grep` | direct caller `ValidateConnectorSetting` (`dingtalk_ai_table.go:100`); function-value registration `builtin.go:53` (grep; CodeGraph miss, codegraph#1820 class) |
| `Registry.OpenFromConfig` | CodeGraph callers/node + read | `ConnectorService.TestConnector` (`service/connector.go:469`), after `CheckFeature("data_source::"+source)` (CE `communityPolicy.CheckFeature` allows any authenticated user, `permission/policy.go:53-61`) |
| `OpenSync` / `OpenPrune` / `ValidateConnectorSetting` | CodeGraph interface callers + read | `SyncRunner.openSyncSession`, `PruneRunner.Run`, `ConnectorService.TestConnector` (via `SettingValidator`, `service/connector.go:477-481`); worker path `TaskWorker.handle` -> `TaskCoordinator.Execute` (`registry.Open`, `Validate`) -> runners |
| `isTransientSyncError` / `syncTaskErrorMessage` | read | `task_worker.go:196` -> `HandleTransientFailure` (persists `err.Error()` to `sync_logs.error_msg`, `dao/sync_task.go:386-401`) |
| `SyncRunner.processDocument` / `DocumentService.Upsert` | read | runner fingerprint skip `sync_runner.go:449` precedes `sink.Upsert`; sink skip `sync_document.go:97-101` |

## Part 1 — doc hunks :5019-5037, :5195-5196

| UNIT (part + doc line) | CLAIM (short) | VERDICT | REASON | EVIDENCE (file:line or command output) | SCOPE (what a fix may touch) |
|---|---|---|---|---|---|
| 1a · 5023-5025 | `ee` registration replaces the lab factory by key | HOLDS | VERIFIED. `Register`/`RegisterConfigFactory` assign into maps; the ee hook runs after line 53, so the last writer wins (both maps must be written by the ee hook to replace both). | `registry.go:64-76`, `builtin.go:53,73` | — |
| 1b · 5025-5027 | ee overlay listing the key duplicates the flat role-integration list | HOLDS | VERIFIED. Concatenation, mapped straight into `useVisibleRoleIntegrationItems`. | `backend-adapter.ts:8-9`, data-source `index.tsx:83-96` | — |
| 1b · 5027-5028 | category cards not duplicated (set filter) | HOLDS | VERIFIED. Groups filter `group.sources` by `availableKeySet`; Other excludes registered keys. | `backend-adapter.ts:11-25`, `constant/index.tsx:174` | — |
| 1c · 5036-5037 | api test-connection route reaches the connector | HOLDS | VERIFIED. handler -> `TestConnector` -> CE `CheckFeature` (allows) -> `OpenFromConfig` -> `ValidateConnectorSetting`. | `handler/connector.go:331-363`, `service/connector.go:462-481`, `permission/policy.go:53-61`, `dingtalk_ai_table.go:98-105` | — |
| 1d · 5023-5024, 5032-5033 | `connector/stub.go`, `ee-extensions.tsx` byte-identical to 43ee1ef65 | HOLDS | VERIFIED. Empty diff. | `git diff --exit-code 43ee1ef65 a21c3efdb0 -- internal/syncer/connector/stub.go web/src/ee-stub/pages/user-setting/data-source/ee-extensions.tsx` -> exit 0 | — |
| 1 · 5019-5020 | upstream 8d301ed26 moved the connector to the enterprise edition | UNVERIFIABLE | The public commit shows the deletion and the `!ee` seam; the downstream ee implementation is not in this tree. | `git show --name-status 8d301ed26`, `connector/stub.go:19-23` | doc wording ("removed from CE") or downstream evidence |
| 1 · 5021-5022 | file = 8d301ed26^ minus `truncateRunes`, package helper used | HOLDS | VERIFIED. Only the local helper removed; `models.go:165` delegates to `utility.TruncateRunes`, same behaviour at limit 50. | `git diff 8d301ed26^ a21c3efdb0 -- .../dingtalk_ai_table.go`, `dingtalk_ai_table.go:346`, `models.go:163-166` | — |
| 1 · 5023-5024, 5195-5196 | CE registers before the no-op ee hook | HOLDS | VERIFIED. | `builtin.go:53,73`, `connector/stub.go:23` | — |
| 1 · 5029-5032 | web entries (enum, category, deleted-file sync, card, form fields, defaults, 17 locales) | HOLDS | VERIFIED (Codex: one row each, all HOLDS). | `constant/index.tsx:68,174,256,449,1419,2774`; `git grep -n dingtalkAITableDescription a21c3efdb0 -- web/src/locales` = 17 | — |
| 1 · 5033-5035 | pins exist and assert the named behaviour | HOLDS | VERIFIED (existence/assertions; the "mutation-checked" wording is the lead's known finding, not re-reported). | `dingtalk_ai_table_registry_test.go:28-82`, `dingtalk_ai_table_test.go` = 8d301ed26^, `dingtalk-ai-table.test.ts:14-70` | — |
| 1 · 5035-5037 | lab runs no syncer process; no DingTalk sync observed at runtime | UNVERIFIABLE | Runtime observation history cannot be shown from source. Checked-in compose starts api/ingestor/admin only (consistent), while `--syncer` reaches the factory and worker, so the sentence is not a reason the L-text holds. | `docker/compose.go-app.yml:82,156,193`, `cmd/ragflow_server.go:332,678` | doc wording |

## Part 2 — existing L-text over connectors / the syncer

| UNIT (part + doc line) | CLAIM (short) | VERDICT | REASON | EVIDENCE (file:line or command output) | SCOPE (what a fix may touch) |
|---|---|---|---|---|---|
| 2 · 903-909 | syncer transient classification matches the tokens / status text | HOLDS | VERIFIED. The paragraph is about Qdrant error text; DingTalk errors reach the same classifier: `DingTalk API returned HTTP 503: ...` matches `http 503`; transport errors via `net.Error`/text. Side note (not a claim violation): `HTTP 408` and body-only words are classified by the whole text, body included. | `transient_error.go:61-85`, `dingtalk_ai_table.go:300-316`, `task_worker.go:195-197` | — |
| 2 · 1233-1234 | `content_hash` plan input depends on the sync commit | HOLDS | VERIFIED. DingTalk sets `Fingerprint` (xxh3 of blob); the sink uses it as `contentHash`, NULL until the fenced commit. | `dingtalk_ai_table.go:357-365,417-420`, `sync_document.go:86-90,156-161,324-326` | — |
| 2 · 2085-2098 | `IsJoinedTenant` connector access | HISTORY | VERIFIED. Labelled "Until rc2 (history)". | `go_lab_rebase_prompt.md:2089` | — |
| 2 · 2099-2108 | members get connector `use`/`run`; lookup errors stay errors | HOLDS | VERIFIED (Codex). | `permission/database_source.go:1168-1184`, `permission/policy.go:552-573` | — |
| 2 · 2117-2123 | auto-parse after a connector sync checks dataset `run` | HOLDS | VERIFIED. `StartParseDocuments` -> `IngestDocuments` -> `CheckDocumentWrite(..., OperationRun)`. | `document_parse.go:199`, `document_ingest.go:61` | — |
| 2 · 2587-2597, 2603-2619 | publish after clear, hash committed last, fenced commit | HOLDS | VERIFIED (Codex), order re-read by wrapper. | `document_parse.go:180-210`, `sync_document.go:255-326` | — |
| 2 · 2590-2591 | "the clear's pre-purge hook ... writes the NULL right before the purge, after every refusal" | FALSE | VERIFIED (wrapper). Two refusals sit after the purge: `requireDocumentParserFeature` and `CheckDocumentWrite(..., OperationRun)` run inside `IngestDocuments`, which `StartParseDocuments` calls after `clearParseResults` (beforePurge -> `forkGuard.Purge` -> task reset -> counters/chunks) and after `opts.Publish`. Scenario: a changed DingTalk record (any connector) in a dataset that no longer grants the connector owner `run`: hash NULLed, prior tasks/chunks removed, new source published and the old object retired (doc: "also when the attempt then fails"), then the enqueue is refused; every later sync repeats it. Pre-existing (d913e2dab6, ancestor of 6df536d038), all connectors, not U7-introduced; the restored connector reaches it through `--syncer`. | `document_parse.go:180-199`, `document_parse.go:470-490` (comment "after every refusal" at :476), `document_ingest.go:58-64`, `sync_document.go:307` | L32 wording, or move the run/feature check before `clearParseResults` in the sync parse start (shared code; register entry, not U7) |
| 2 · 2598-2602, 2620-2626 | unchanged-content path re-aligns the name / skip path writes rename, file row, metadata | FALSE | VERIFIED (wrapper; refined from Codex). True inside `Upsert`, but unreachable for a fingerprint-emitting connector: the runner returns Skipped at `sync_runner.go:449` when `StoredFingerprint == Fingerprint`, before `sink.Upsert`. DingTalk's fingerprint is the fields blob only, while the name (`SemanticIdentifier`) and metadata carry `sheet.Name`: a renamed sheet with unchanged fields keeps the old document name and `sheet_name` metadata. Also: for such connectors the "next sync finds the hash equal and skips" is the runner skip, not `sync_document.go:97-101`. Pre-existing (same comparison at `8d301ed26:sync_runner.go:409`), applies to every connector that sets `Fingerprint`. Prod parity not checked. | `sync_runner.go:449-451`, `dingtalk_ai_table.go:329-366`, `sync_document.go:97-101,439-459` | L32 wording (scope to connectors without `Fingerprint`, cite the runner skip), or shared runner skip; register entry, not U7 |
| 2 · 2648-2651 | syncer mode refuses fork-profile changed-source reparse before publish | HOLDS | VERIFIED (Codex). | `forkrun/admit.go:91-92`, `document_parse.go:466-481` | — |
| 2 · 2663-2664 | "retry" = next emission; window-only selection follows its checkpoint | HOLDS | VERIFIED. DingTalk selects by time window and resume anchor (fingerprint attached, not used for selection); NULL hash -> empty stored fingerprint -> runner reaches `Upsert`. | `dingtalk_ai_table.go:158-185,466-485`, `sync_document_id_resolver.go:125-139` | — |
| 2 · 2557-2665 | resume / checkpoint / anchor-restart semantics | HOLDS | VERIFIED. Anchor = last SourceID of a batch; missing anchor wraps `ErrSyncResumeInvalid`; runner restarts within `MaxAnchorRestartCount`. | `dingtalk_ai_table.go:448-486`, `sync_runner.go:142-147,225-243` | — |
| 2 · 5005 | D6: no new sink beyond design §1's test-connection sink | FALSE | VERIFIED (wrapper). A second, separate sink is reachable: on a sync/prune failure the worker persists `err.Error()` (DingTalk reply body included, up to 32 MiB) into `sync_logs.error_msg` (`syncTaskErrorMessage`, `HandleTransientFailure`), served by the sync-log list API (`json:"error_msg"`), and logs it with `zap.Error`. Design §1 (design_u7.md:38-43) names only `handler/connector.go:363`. The sinks pre-exist at the base and sibling connectors use them; likely the same "upstream class, not a D6 site" verdict, but the record does not state it. New task-event messages are fixed strings (no new sink there). | `task_worker.go:196,271-276,290-305`, `dao/sync_task.go:386-401`, `entity/connector.go:207,225`, `handler/connector.go:236-246` | design_u7.md §1 (name the sync-log sink and its class); RC-638 entry may absorb the 32 MiB body into `error_msg` |
| 2 · contracts since 8d301ed26 | connector/session/checkpoint/interface contracts the restored file follows | HOLDS | VERIFIED. Diff of `internal/syncer` since 8d301ed26: shared changes are fixed-text task events, `ToValidUTF8` filename cut, `MustJSON` in siblings, SSRF body re-read, `TruncateRunes` move; no new required method, checkpoint field or error-wrapping contract. `Fetcher` only for `FetchRef` (DingTalk ships `Blob`). | `git diff 8d301ed26 a21c3efdb0 -- internal/syncer`, `connector/interface.go`, `sync_runner.go:453-463` | — |

## Counts

HOLDS 20, FALSE 3, STALE-CITE 0, HISTORY 1, UNVERIFIABLE 2 (wrapper grouping; Codex's own count over its finer rows: 23 HOLDS, 3 FALSE, 1 HISTORY, 2 UNVERIFIABLE).

Non-HOLDS rows:
- 1 · 5019-5020 UNVERIFIABLE — downstream ee implementation not in tree.
- 1 · 5035-5037 UNVERIFIABLE — runtime observation; compose consistent; `--syncer` reaches the connector.
- 2 · 2085-2098 HISTORY — pre-rc2 access text.
- 2 · 2590-2591 FALSE — run/feature refusal after purge and publish (pre-existing, all connectors).
- 2 · 2598-2602, 2620-2626 FALSE — runner fingerprint skip bypasses the rename/metadata realignment for fingerprint connectors incl. DingTalk (pre-existing).
- 2 · 5005 FALSE — sync-log `error_msg` sink (and worker log) not covered by design §1 (pre-existing sink, coverage gap in the record).
