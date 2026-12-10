# U7 design r1 review (sol r1, 2026-12-10)

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.176.0; exit 0; Codex verdict REVISE). Findings were verified and re-graded by the reviewing agent, which gives the final verdict APPROVE WITH CHANGES.
Scope: `inputs/u7/design_u7.md` at `spike/go-qdrant-rc1` `6df536d038`. Read-only; Codex left the tree unchanged
(`git status --short` identical before/after; `.serena/project.yml` md5 unchanged).

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `RegisterBuiltIns` | `codegraph callers` | `newConnectorRegistry` (`service/connector.go:145`, API), `NewSyncer` (`syncer/syncer.go:58`, no lab process), registry/connector tests (16) |
| `registerBuiltIn` | `codegraph impact` | only `RegisterBuiltIns`; registers both the config factory and the task-context factory (`builtin.go:85-97`) |
| `registerEnterpriseBuiltIns` | `codegraph callers` | one caller, `builtin.go:72`; `!ee` stub empty |
| `truncateRunes` (connector) | `codegraph callers` | `airtableRecordTitle`; `models.go:165` delegates to `utility.TruncateRunes` (separate `agentic_rag` def unrelated) |
| `DataSourceKey` | grep (web, literals) | `constant/index.tsx`, `backend-adapter.ts(+test)`, `hooks.ts(+test)`, `interface.ts` (`IDataSourceInfoMap = Record<DataSourceKey,...>`), `interfaces/database/dataset.ts` |
| `DataSourceCategoryGroups` | grep | `getCategorizedDataSourceKeys`, `backend-adapter.test.ts:27-37` |
| `getAvailableDataSourceKeys` | grep | `data-source/index.tsx:85`, `getCategorizedDataSourceKeys`, adapter tests |
| `data_source::<source>` feature check | read | `service/connector.go:296,417,466,573`; CE `communityPolicy.CheckFeature` allows any non-empty feature |
| connector credentials | read | `dao/connector_credentials_migration.go:65` and `common.DecryptConnectorCredentials` are generic on `config["credentials"]`: no per-source list |

## Findings

| # | UNIT | VERDICT | Sev | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| 1 | U7 §3 (G2 pin) | NOTE | Low | The named mutant bites, but not through the test the record implies. Inverting the host check in `validateDingTalkAITableAPIBaseURL` turns OpenSync/OpenPrune red: they use `dingTalkAITableAPIBaseURL` through `validateStatic`. The base-URL reject test cannot kill it, because `http://example.com` fails the scheme clause first and `doJSON:283` re-checks scheme and host. The "drop only the host clause" cell is unpinned. It is near-equivalent, since `doJSON:283` still blocks the request. | `8d301ed26^:…/dingtalk_ai_table_test.go:253-267` (`apiBaseURL: "http://example.com"`, asserts only `errors.As(ConnectorValidationError)`); `…/dingtalk_ai_table.go:283` (doJSON check), `:321-325` (validate) | §3: name OpenSync/OpenPrune as the killing tests. Optional lab assert: `https://evil.example` on `Validate` returns the base-URL message. The restored test stays verbatim. | VERIFIED |
| 2 | U7 §3 (W4 pin) | CHANGE | Medium | "has form fields" can pass with all three DingTalk fields gone: `getDataSourceFieldsWithExtras` always appends the common `sync_deleted_files` checkbox, so a non-empty check proves nothing. W1's visibility entry is also unpinned. | `constant/index.tsx:602-610,3042-3055`; `design_u7.md:52,65` | W4 asserts the three field names (`config.credentials.access_token` Password+required, `config.table_id`, `config.operator_id`) and `DataSourceFeatureVisibilityMap.dingtalk_ai_table.syncDeletedFiles === true` (or the checkbox's `shouldRender()` from `getDataSourceFieldsWithExtras`; `isDataSourceFeatureVisible` is not exported); use the literal `'dingtalk_ai_table'` in the availability assert. | VERIFIED |
| 3 | U7 §4 (runtime check) | CHANGE | Low | The expected failure text is wrong and the probe needs the network: an unregistered key on test-connection answers `CodeNotImplemented` "connector source is not implemented: dingtalk_ai_table" (service wraps `UnsupportedSourceError`), never the raw registry text; a dummy token sends a real request to api.dingtalk.com. Also §1 says create reaches the config factory; it does not (only test-connection does). | `service/connector.go:469-474`; `handler/connector.go:108-111`; create path `service/connector.go:286-350` has no registry call | §1/§4 wording: probe test-connection with `table_id`/`operator_id` set and an empty token; expect `CodeDataError` "DingTalk access_token is required" (no network); the negative control is the not-implemented text. | VERIFIED |
| 4 | U7 §1 (D6) | CHANGE (wording) | Low | Conclusion stands; the reason should change. The test-connection sink (`handler/connector.go:363`) is not one `085dc5e88` opened (that commit touched only `:392,:423` in this file), so D6 does not cover it, and the sink printed the same connector's text before the deletion and in prod. The sibling argument holds (airtable/gitlab/bitbucket/gmail print reply bodies). The C1 precedent differs in kind: Qdrant is lab infrastructure whose replies can name lab container paths; DingTalk replies describe the tenant's own external account, the token travels only in a header and the host is fixed. Transport text: `doJSON` returns the raw `Do` error (`*url.Error`). It carries the fixed public URL with the tenant's own `tableID`/`operatorId` and DingTalk's resolved address, not a lab-infrastructure address (amendment §3 row `:106` concerns the lab Qdrant host:port). That is the same class as every sibling connector's raw `Do` error, which U10 classed as upstream text (`enum_u10.md:55`). | `git show 085dc5e88 -- internal/handler/connector.go`; `d6_rereview_amendment.md:9-19,66-79,94-106`; `airtable.go:854`, `gitlab.go:319,349`, `bitbucket.go:489`, `gmail.go:896` | §1 D6 bullet wording only. | VERIFIED |
| 5 | U7 G1 (restored code) | REGISTER | Low | Pre-existing, prod-identical: (a) the connector's `http.Client` follows redirects and Go copies the custom `x-acs-dingtalk-access-token` header across hosts (only Authorization/Cookie-class headers are stripped); reachable only if api.dingtalk.com (TLS, fixed host) itself redirects. (b) `doJSON` reads up to 32 MiB and prints the whole non-2xx body in the error; siblings cap at 4096 bytes. Neither is a U7 regression. | `…/dingtalk_ai_table.go:66` (`http.Client{Timeout}`), `:298` (header), `:305` (`LimitReader` 32 MiB), `:310` (`HTTP %d: %s`); `gitlab.go:318` (4096 cap) | Production bug register entry (class per register rules), not a U7 fix loop; U7 restores verbatim. | VERIFIED (code); exploit path SUSPECTED |
| 6 | U7 §3 (G2 ValidateConnectorSetting) | NOTE | Low | The restored settings test passes the same config to the receiver and the request, so a mutant `return c.Validate(ctx)` survives. | `…/dingtalk_ai_table_test.go:235-251` | Optional lab assert with an empty-token receiver and a full request (or the reverse). | VERIFIED |
| 7 | U7 §5 (ee note) | NOTE | Low | The web analog of the Go ee note: `data-source/index.tsx:93-94` maps `dingtalk_ai_table` to `dingtalk_wiki`/`dingtalk_drive` role keys, which suggests the ee overlay contributes `dingtalk_ai_table` through `eeDataSourceKeys`. With W1 in the enum too, an ee build would list the key twice in `getAvailableDataSourceKeys`. Not this tree's build. | `backend-adapter.ts:8-9`; `data-source/index.tsx:92-94`; `ee-stub/.../ee-extensions.tsx` (`eeDataSourceKeys = []`) | One line in the §5 rebase-prompt ee note. | SUSPECTED (ee repo not visible) |

Codex items killed or downgraded:
- Codex F1 graded High (redirect header leak): downgraded to Low/register (row 5). It needs DingTalk's fixed TLS host to redirect, and the code is prod-identical.
- Codex F3a ("G4 misses the task-context factory"): rejected. G3 is one `registerBuiltIn` call, which registers both factories together (`builtin.go:85-97`). Dropping only one is a mutant of the shared helper, outside U7's diff, and the lab runs no syncer.
- Codex F3b (settings test with the same receiver and request config) kept as row 6. Codex said the full host-check inversion is caught, which is correct (through the positive-path tests). Row 1 adds only that the reject test alone does not catch it.
- Codex F2 graded Medium (D6 disposition): downgraded to Low wording (row 4). The sink predates `085dc5e88`, and the reply and transport text is the same class as the siblings.

## Verified clean

- Q1 enumeration: no post-`8d301ed26` Go source allowlist exists. The only per-source sites are `builtin.go`, the CE
  feature check (allows any feature) and generic credential encryption. Web: `IDataSourceInfoMap` is a full
  `Record<DataSourceKey,…>` (covered by the W1 info card). The visibility map is `Partial`. `DataSourceCategoryGroups`
  is covered by W2. Both adapter tests derive their key lists from the enum. `constant/index.test.tsx` and
  `hooks.test.ts` assert no exact key lists. The source `Select` options derive from `Object.keys(DataSourceKey)`. No
  other `Record<DataSourceKey>` exists.
- Docs: `docs/guides/data_source/data_source_configuration.md:562` ("## Dingtalk AI Table") and the categories guide
  (Business systems lists Dingtalk AI Table) are still present at HEAD. They match W2's placement and need no change.
- Q2 compile: `git diff 8d301ed26^ HEAD` on `models.go`/`interface.go`/`registry.go` adds only `truncateRunes` plus its
  import. `configAnyMap`, `configInt(value, fallback int)`, `stringConfig`, `firstNonEmpty`,
  `ConnectorValidationError{Message}`, `connectorSettingValidationTimeout` and `xxh3` v1.1.0 (go.mod:87) are unchanged.
  The only top-level collision of the restored file and its test with the package is `truncateRunes`. `writeJSON`,
  `dingTalkAITableTestHTTPClient` and the others are free. No package-wide static test (AST or file scan) exists that
  a non-`connectorRequest` client would trip.
- The 17-locale list matches `8d301ed26^`, and the icon exists. `dataSourceFieldBaseId` is present in only 6 locales at
  HEAD. That is pre-existing and was not re-verified as an en fallback.
- The CE stub `ee-stub/hooks/use-visible-role-integration-items.ts` returns every item. Design §1 is confirmed.

## Tests touched

None run (design review). Pins assessed statically.

## Verdict

Codex's own verdict was REVISE, driven by its F1 (High, redirect header) and F2 (Medium, D6). After verification,
both are downgraded (rows 5 and 4), and F3a is rejected.

Reviewing-agent verdict: **APPROVE WITH CHANGES.** Rows 2-4 are record edits (W4 asserts, runtime probe, D6 wording).
Row 5 goes to the bug register. Rows 1, 6 and 7 are optional.
