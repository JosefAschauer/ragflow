# U7: DingTalk AI Table kept (D7) — enumeration and design r2 (2026-12-10)

r2 folds sol r1 (`../../review_u7design_sol_r1.md`, APPROVE WITH CHANGES): findings 2-4 applied, 1/6/7 taken
as optional pins/notes, 5 goes to the production bug register (pre-existing in prod, not a U7 regression).

Base: `spike/go-qdrant-rc1` at `6df536d038` (U15 merged the v1.1.0 tree). Ruling: PLAN §1 D7 ("Keep"), the rule
"How kept capabilities are carried" (lab code in untagged files; one line per call site; upstream `!ee` stubs stay
byte-identical). Decision B: U7 runs after U15 and the first measurement (S3 done), amends its own L-sections and
re-runs the verifier in its commit.

## 1. Hard facts (lead-verified this session)

- Upstream deletion: `8d301ed26` (28 files). Its non-DingTalk hunks are already in the lab tree from the merge and are
  generic seams, kept as the tag has them: `sync_document.go` name re-align (ruling DS), `registerEnterpriseBuiltIns`
  call + `connector/stub.go`, `models.go` `truncateRunes` (now `utility.TruncateRunes`, `b1b7205d2d`),
  `dynamic-form.tsx` disabled wrapper, `ee-extensions.tsx` stub, `data-source-detail-page` and `hooks.ts` ee calls.
- The deleted Go connector at `8d301ed26^` is byte-identical to production's
  `/home/jo/rf/ragflow_p1/internal/syncer/connector/dingtalk_ai_table.go` and its test (`diff` empty both).
- `git grep` of every DingTalk-AI-Table spelling at `8d301ed26^` vs HEAD over `internal web/src cmd docker conf`:
  pre-deletion = `builtin.go:53` registration, 17 locale keys `setting.dingtalkAITableDescription`
  (az bg de en es fr id it ja ko pt-br ru tr uz vi zh-traditional zh; `ar.ts` never had it), and six spots in
  `data-source/constant/index.tsx` (enum, feature visibility, info card, form fields, default values). HEAD = only
  `data-source/index.tsx:93-94` (role-integration id mapping, kept by the tag; the CE stub
  `ee-stub/hooks/use-visible-role-integration-items.ts` returns every item).
- Still present at HEAD: icon `web/src/assets/svg/data-source/dingtalk-ai-table.svg`; locale keys
  `dataSourceFieldAccessToken`/`dataSourceFieldBaseId`/`dataSourceFieldOperatorId` (used by other sources).
- Post-deletion structure the old diff cannot supply: `DataSourceCategoryGroups` (`constant/index.tsx:110`, from
  `176aeca6e6`). `backend-adapter.test.ts` "registers every built-in source in exactly one category" requires every
  `DataSourceKey` in exactly one group.
- Connector-package drift since `8d301ed26`: the restored file must not define `truncateRunes` (now in `models.go`,
  delegating to `utility.TruncateRunes`). No other commit in `git log 8d301ed26..HEAD -- internal/syncer/connector/`
  changes an interface the connector uses (compile check in U7 confirms).
- `Registry.Register`/`RegisterConfigFactory` replace by key (`registry.go:65-76`). An `ee` build that also
  registers `dingtalk_ai_table` in `registerEnterpriseBuiltIns` (called after the lab line, `builtin.go:72`) wins;
  no panic.
- The lab runs no syncer process (`docker/compose.go-app.yml`: api, ingestor, admin only). The api serves the
  connector create and test-connection routes, which reach the registry's config factory.
- D6 reach (r2 wording, sol F4): the restored `doJSON` puts the DingTalk reply body into the error (`HTTP %d: %s`),
  and `Validate` wraps it into `ConnectorValidationError`, which the test-connection sink `handler/connector.go:363`
  answers with `err.Error()`. `085dc5e88` did not open that sink (it touched only `:392` and `:423` of that file), and
  U10 classed this sibling-connector text as upstream (`inputs/u10/enum_u10.md:55`): the tag keeps the same class in
  `airtable.go:854`, `gitlab.go:319,349`, `bitbucket.go:489`, `gmail.go:896`. The transport text carries the fixed
  public URL and the tenant's own ids, no lab infrastructure address. Not a D6 site.
- Pre-existing in prod, not fixed here (sol F5, to the register): the default HTTP client follows redirects and
  copies the custom token header; `doJSON` reads up to 32 MiB and puts the whole error body in the text (siblings
  cap at 4096 bytes).

## 2. Writers/sites (the enumeration)

| # | File | Change | Kind |
|---|---|---|---|
| G1 | `internal/syncer/connector/dingtalk_ai_table.go` | restore from `8d301ed26^`, minus its `truncateRunes` (`:422-428`) | lab file (prod copy) |
| G2 | `internal/syncer/connector/dingtalk_ai_table_test.go` | restore from `8d301ed26^` (6 tests) | lab file |
| G3 | `internal/syncer/connector/builtin.go` | one line `registerBuiltIn(registry, "dingtalk_ai_table", NewDingTalkAITableConnector)` at its old slot (after `s3_compatible`) | one-line divergence |
| G4 | `internal/syncer/connector/dingtalk_ai_table_registry_test.go` | new pin `TestRegisterBuiltInsOpensDingTalkAITable`: `RegisterBuiltIns` + config-factory open of `dingtalk_ai_table` yields `*DingTalkAITableConnector` | lab pin |
| W1 | `web/src/pages/user-setting/data-source/constant/index.tsx` | restore the 5 pre-deletion entries (enum `DINGTALK_AI_TABLE`, visibility `syncDeletedFiles`, info card, 3 form fields, default values) | lab hunks |
| W2 | same file, `DataSourceCategoryGroups` | add `DataSourceKey.DINGTALK_AI_TABLE` to `BusinessApplications`, after `AIRTABLE` (lab choice: structured-records app, like Airtable) | lab hunk |
| W3 | 17 locales (list above) | restore `dingtalkAITableDescription` with the pre-deletion text, at its old neighbour | lab hunks |
| W4 | `web/src/pages/user-setting/data-source/dingtalk-ai-table.test.ts` (beside `backend-adapter.test.ts`) | pin (r2, sol F2): the literal `'dingtalk_ai_table'` is in `getAvailableDataSourceKeys()` and in the `BusinessApplications` group; `generateDataSourceInfo(t)` has its card; the source's fields are exactly the three names `config.credentials.access_token` (Password), `config.table_id`, `config.operator_id`, all required (the common checkbox from `getDataSourceFieldsWithExtras` excluded); `DataSourceFeatureVisibilityMap.dingtalk_ai_table.syncDeletedFiles === true`; default values carry `source: 'dingtalk_ai_table'` | lab pin |

Untouched by rule: `connector/stub.go`, `ee-stub/.../ee-extensions.tsx`, `ee-stub/hooks/...`, `models.go`,
`sync_document.go`, `hooks.ts`, `data-source-detail-page/index.tsx`, `dynamic-form.tsx`, `data-source/index.tsx`.

Sidecar: `vision_sidecar/vendor` carries the Python connector (manifest), but `sync_data_source` is not a lab mode.
Nothing in the sidecar changes.

## 3. Pins and mutants

- G4: mutant = delete the G3 line → red.
- G2: the six restored tests green. Mutant = invert the base-URL host check in `validateDingTalkAITableAPIBaseURL`
  → red through OpenSync/OpenPrune (sol F1: the reject test fails on the scheme first). G4 adds two lab asserts:
  `https://example.com` is rejected by the base-URL check (host clause), and `ValidateConnectorSetting` validates the
  request config, not the receiver's (an empty-token request on a full receiver answers the missing-credential
  error; sol F6). Mutants: drop the host clause → red; `return c.Validate(ctx)` → red.
- W4: mutants = remove the enum value (and its dependants) → red; drop one form field → red; drop the visibility
  entry → red; drop W2 → W4 and the existing `backend-adapter.test.ts` "exactly one category" test red.

## 4. Verification

- `WT=<tree> bash …/inputs/u3/wp17run.sh test --test ./internal/syncer/connector/...` then the unit tier as the
  runner runs it; `build --go`, `ld.lld` 20, `--api`/`--admin`/`--ingestor` help.
- Web: jest on `user-setting/data-source`, then the full suite against the 32-line known-red list
  (`inputs/u3/web_known_red_tag_v110.txt`); `tsc` baseline; lint on changed files.
- Rebase-invariant verifier after the doc amendment.
- Runtime (after a lab deploy of binary + web bundle): the data-source page lists "Dingtalk AI Table" under
  Business applications; a test-connection call (sol F3) for `source: dingtalk_ai_table` with `table_id` and
  `operator_id` set and an empty token answers `CodeDataError` "DingTalk access_token is required" (no network),
  not `CodeNotImplemented` "connector source is not implemented: dingtalk_ai_table"
  (`service/connector.go:469-474`, `handler/connector.go:108-111`). Create never touches the registry. The sync
  path itself stays **UNVERIFIED** in the lab (no syncer process, no DingTalk account).

## 5. Rebase-prompt amendment (same commit)

- D7 bullet (`go_lab_rebase_prompt.md` ~5010): add a DingTalk line: lab file `dingtalk_ai_table.go` (prod copy),
  registration `builtin.go` one line beside `registerEnterpriseBuiltIns`, web hunks W1-W3, the pins, and the ee-build
  note (ee registration after the lab line replaces it; if the ee overlay also lists the key in `eeDataSourceKeys`,
  as `data-source/index.tsx:92-94` suggests, an ee build lists it twice: check on the next merge, sol F7).
- Seams list (~5175): `internal/syncer/connector/stub.go` `registerEnterpriseBuiltIns` (registers none): the lab
  line above it registers DingTalk; `ee-stub/.../ee-extensions.tsx` stays byte-identical.

## 6. Failure states

- Compile drift in G1 against the current connector package: fix in G1 only (no shared helper change); if the fix
  needs a shared-type change, stop and report.
- The web full suite shows a red test outside the 32-line list: stop and report.
- Deploy: as the U15 record (`inputs/u15/record.md`) with the web bundle step; rollback = previous binary + bundle.

## 7. Diff review r1 (sol, `../../review_u7diff_sol_r1.md`, APPROVE WITH CHANGES)

- F1: this record and both U7 reviews are committed with the unit.
- F2: the rebase prompt's ee note now says an `ee` build duplicates the key only in the flat available-key list
  (role-integration items), not in the category cards.
- Verifier: **not re-run.** Only a cite check so far: no L-section names by path a file U7 changes, except L77's
  locale guard (`locale-keys.test.ts`), which passed in the full web suite; the new D7 DingTalk bullet's cites were
  checked by the diff review (Q4). A path grep misses invariants named by symbol or behaviour, so the U14-V-style
  check (`inputs/u14/brief_u14v_diffcheck.md`) scoped to U7's diff gates the deploy.
- tsc: 69 errors on base `6df536d038` and on U7, identical sorted sets (`res/summary.txt`).

## 8. Verifier (sol r1, `verify_u7_sol_r1.md`, 2026-12-10)

One round, read-only. The checks covered the doc hunks' behavioural claims and the L-text over connectors and the syncer,
with `--syncer` counted as reach. HOLDS 20, FALSE 3, HISTORY 1, UNVERIFIABLE 2. The lead re-read every non-HOLDS row
at the code. None is a U7 code defect, so the binary `ac3469b5…` stays valid.
- FALSE L32 "after every refusal": the enqueue's refusals come after the clear and publish. This is **RC-639** (C), and
  L32 now names those refusals.
- FALSE L32 re-alignment on the unchanged path: the runner's fingerprint skip comes first. This is **RC-640** (C), and
  L32 now states it.
- FALSE "no new D6 sink" (§1 above): `sync_logs.error_msg` also stores the reply body in `--syncer` mode. It is the
  same class as the siblings' sinks (upstream, not a D6 site). It is added to **RC-638**.
- UNVERIFIABLE "moved to the enterprise edition": reworded to "removed from the community tree".
  UNVERIFIABLE "no syncer process": consistent with the compose, so the text is kept.
- The lead's own finding: "Each was mutation-checked" is reworded to "each pin file". Two restored tests have no
  targeting mutant.
