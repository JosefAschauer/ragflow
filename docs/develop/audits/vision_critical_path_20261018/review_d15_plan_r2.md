# Review r2: d15_rc3_plan.md (r1, amended after review_d15_plan_r1.md) — final round under the cap

Reviewer: codex gpt-6-astra (profile: default), TIER complex, plus an in-model verification pass that re-read every
cited line. Raw Codex output: scratchpad `codex_d15_r2.out` (session bfbe5002). Codex returned SHIP with no new
findings. The verification pass found four plan defects Codex did not report (R2-1..R2-4) and three low gaps
(R2-5..R2-7), so the verdict below is the verification pass's, not Codex's. Static review only. Nothing was built,
run or written outside this file. Codex left the tree untouched: `git status --short` was identical before and after (2116 lines).

## Impact checked

| Symbol / path | Tool | Callers / writers / readers found |
|---|---|---|
| `AnswerFrame`, `forkTurn` | codegraph callers (worktree) | built only in `forkTurn` (service/chat_fork.go:225) + contract tests; decoded by `read_answer` (canonical_answer.py:737, strict `fields(frame, ANSWER_FIELDS)`) |
| `run_turn` request handling | read | `turn["request"]` is the client body (contract.go:77 "the client's body as received"), passed as `**req` to `async_chat`/`rag_agent`; `req.pop("llm_id")` -> `BoundaryError("chat_model_override")` (canonical_answer.py:547-548) |
| `get_tenant_default_model_by_type` readers in answer mode | grep (CodeGraph Python edges miss importlib) + read | dialog_service.py:478/488/623/1224/1676, :4983 `_resolve_dialog_chat_model_types`; vision_pipeline.py:5784, :5874, :5930-5932, **:6098 `expand_vision_hits` (called from async_chat dialog_service.py:2048; not in the plan's list)**; all with `dialog.tenant_id` |
| Peewee `Tenant` (db_models.py:1141-1170) | read | 14 of rc3's 16 columns (no `decision_id`/`tenant_decision_id`) + 4 fork-only `vision_retrieval_id`/`vision_rerank_id` (+ twins) |
| Tenant-default writers | git grep 7030143dd + `git show 03c124615` | lab `newOwnerTenant`/`addTenantForAdmin` (admin/service.go:1291-1330, bootstrap.go:374-395), labdata `mapTenant` (columns.go:283-297) + `mapUserTenant` (:316-327) via importer.go:573-589; rc3 writes defaults into `entity.UserTenant` (rc3 admin/service.go:283-290, service/user.go:215), `SetTenantDefaultModels` |
| `GetOwnerByTenantID` / `migrateTenantDefaultModels` | `git show 03c124615` | owner rule: joined owner (`Take`, no order) else joined `user_id == tenant_id`; copy into owner-or-personal rows of any status |
| `migrateMessageReferences`, lab `ConversationHistoryUpdate` append | `git show` both revs | lab fork persist writes `message_position` explicitly (dao/conversation_history.go:194-197 at 7030143dd), so rc3's explicit-position path maps every fork reference to its own message |
| `resetDocumentTasks`, `PrepareDocumentTaskForCleanup`, `DeleteIfTerminal` | codegraph callers; read (worktree) | clearParseResults, resetForkDocument; no production writer moves a terminal row back to CREATED (grep) |
| `ApplyDatasetParserConfig`, `NewForkGuard` | codegraph callers | route router.go:372 -> handler -> service only; `ForkGuard(ctx, db, kbIDs)` is dataset-scoped; rc3 web hook `use-apply-dataset-parser-config.ts` |

## F1-F8 closure

| # | closure | evidence |
|---|---|---|
| F1 | closed | §5b keeps `{"id": docIDs}` |
| F2 | closed (UI gap R2-6) | §5a-3 refusal after permissions, dataset-scoped guard fits `ForkGuard(kbIDs)` |
| F3 | closed | §5a-4; the lab's explicit `message_position` makes rc3's migration lossless for fork turns |
| F4 | **partly** | the transport exists, but the plan names no carrier and the only per-turn field cannot be it (R2-1), miscounts the columns (R2-3), does not scope the adapter to the turn's tenant (R2-4), lists no writers for the new source of truth (R2-2) |
| F5 | closed | §9 window and DB+binary rollback |
| F6 | closed | §8.7a |
| F7 | closed at plan level | §8.6 pre/post per-tenant checks |
| F8 | closed (low residue R2-7) | §4 row |

## Findings

### R2-1 - medium - lab regression risk - VERIFIED (code) / plan text ambiguous: option A names no frame field to carry the values, and the existing `request` field cannot carry them
The plan says Go "adds the same 16 values to the turn request it already sends the answer worker" but names no
field. The frame has one per-turn request field, and it is the client's body as received
(internal/forkanswer/contract.go:77-78). `run_turn` refuses `req.pop("llm_id")` with
`BoundaryError("chat_model_override")` (vision_sidecar/canonical_answer.py:547-548) and passes the rest as `**req` to
`dialog_service.async_chat`/`rag_agent` (:605, :639, :648).
Failure: if the values ride in `request`, every turn that carries `llm_id` is refused as a model override, and the
other keys leak into the vendor's kwargs.
Fix: a new top-level frame key (e.g. `tenant_defaults`), built by Go. That is a two-sided wire-contract change the
plan does not list: Go `AnswerFrame`, ANSWER.md ("exactly its keys"), Python `ANSWER_FIELDS` (strict
`fields(frame, ANSWER_FIELDS)` at :740), contract tests on both sides, and one shared golden (cross-boundary rule).

### R2-2 - medium - lab regression risk - VERIFIED: the owner row becomes the only source of defaults, but the plan updates only its readers, not the lab's writers
§5a lists `forkquery/labdata/columns.go:286-290` and `importer.go:640` among the readers to replace. `mapTenant` is a
writer: the importer writes `TenantDefaults` into `entity.Tenant`, and `mapUserTenant` (columns.go:316-327) copies the
owner row without defaults. The lab-kept L33 bootstrap is a second writer. In the worktree `newOwnerTenant` (internal/admin/service.go:1517, conflict
at :1542) still sets `LLMID` etc. on `entity.Tenant` on the HEAD side. `addTenantForAdmin`
(internal/admin/bootstrap.go:372, lab-only, not conflicted) creates the owner `UserTenant` without defaults.
rc3 writes the defaults into the membership it creates (03c124615 admin/service.go:283-290, `CreateUser` in the
worktree conflict at :237-322; service/user.go:215). The §5b admin row says only "lab L33 bootstrap kept, one
`addTenantForAdmin`" and does not say which side's default write survives.
Failure: after the merge, a re-imported lab dataset tenant and a bootstrap-created admin tenant have NULL owner-row
defaults. In the fork chat the adapter then answers NULL and `run_turn` raises "No default chat model for tenant."
(:577, a setup TurnError). In ingestion `dao.TenantDefaultModels` returns empty, so `admitModels` gets an empty llm_id.
Fix: add the writer list to §5a as its own enumeration: importer `mapUserTenant(row, defaults)`, `newOwnerTenant` and
`addTenantForAdmin` (both branches) write into the owner membership as rc3 does, the register path in silent
`service/user.go`, and `SetTenantDefaultModels`. Add one pin per writer: the defaults read back through
`dao.TenantDefaultModels`.

### R2-3 - low - lab regression risk - VERIFIED: "exactly those 16 masked tenant columns" does not match the fork model
The Peewee `Tenant` (vision_sidecar/vendor/api/db/db_models.py:1141-1170) has 14 of rc3's 16 columns and no
`decision_id`/`tenant_decision_id`. narrow_models only masks fields that exist, so 14 get masked. The lab Go
`Tenant` (7030143dd entity/tenant.go) has no decision columns either.
Failure: an adapter that asserts its 16 names against the masked set fails at start (the `schema_unclassified`
style). An adapter written loosely can drift.
Fix: name the 14 columns in the adapter and the frame field. State that the fork-only
`vision_retrieval_id`/`vision_rerank_id` (+ twins) keep their current masking. They are not in the lab Go entity or
`tenantDefaultModelColumns`, so this is pre-existing and not reached by `async_chat`'s default reads (CHAT, TTS,
IMAGE2TEXT only).

### R2-4 - medium - lab regression risk - VERIFIED: the adapter is not scoped to the turn and its tenant
narrow_models installs class-level descriptors once at worker start (canonical_answer.py:128-155). The plan's
values arrive per turn. The frame carries `tenant_ids` (a list of KB tenants), and every reached reader passes
`dialog.tenant_id`. The plan says "absent value = NULL" but does not say which tenant the values belong to or what a
read of another tenant's row returns.
Failure: a read of another tenant's `Tenant` row would silently get NULL defaults or the dialog tenant's defaults,
where a raise is required. A value left over from the previous turn would also be served if the install is not cleared.
Turns run one at a time (`run_turn_sync`), so this is about scoping, not a race.
Fix: specify the following. Go resolves the defaults for the dialog's tenant (`dialog.tenant_id`) through
`dao.TenantDefaultModels`, never the requesting user's membership (rc3's `resolveDefaultConfig` prefers that one).
The frame names that tenant. The descriptor answers only when `instance.id` equals it and raises `schema_divergent`
for any other tenant. The values are installed for one turn and cleared in a `finally`. Pins: another tenant's row
raises, and a second turn does not see the first turn's values.

### R2-5 - low - lab regression risk - VERIFIED: §5a/§8.7 miss the most frequent reached reader
`expand_vision_hits` (vision_pipeline.py:6072, read at :6098 `get_tenant_default_model_by_type(tenant_id, IMAGE2TEXT)`)
is called from `async_chat` (dialog_service.py:2048) on every turn that passes the vision-expansion gate. Its
`except Exception` (:6099, which also returns early on any Exception) does not catch `SideEffectDenied` (a BaseException). A generic adapter serves it, but the
plan's list of reached readers and the §8.7 scripted reads leave it out.
Fix: add it to §5a and one scripted read to §8.7.

### R2-6 - low - lab regression risk - VERIFIED: rc3's apply-parser-config UI is offered on fork datasets
rc3 adds `web/src/hooks/use-apply-dataset-parser-config.ts` (and its caller). With the §5a-3 refusal, that action
would always fail on the qdrant lab, where every dataset is fork-profile.
Fix: in §5c, hide the action for fork-profile datasets as the lab does for other refused upstream actions, or record
that it stays visible and fails.

### R2-7 - low - lab regression risk - VERIFIED: the F8 flip pin models a transition no writer performs
No production writer moves an existing terminal task row back to CREATED (grep of `internal/`). The new pin proves
that `DeleteIfTerminal`'s status filter bites, but not the loop against a real interleaving. Convergence also drops
the lab's "same status as settled" equality: a terminal->terminal flip would delete a row whose log was closed under
the other status. That is acceptable only while no writer flips terminal->terminal.
Fix: record both points in the merge log (no code change).

## Closed by verification (no finding)
- §5a-4: the lab's fork persist writes `message_position` explicitly, so `migrateMessageReferences` attaches each fork
  reference to its own assistant message (prologue excluded). A null reference migrates as `"null"` and is filtered
  by `run_turn` (:568). The plan's pins (migrated readback, two scripted turns) are enough.
- Non-answer sidecar modes: index chunk-stage `TenantRow` is filled by Go. plan/admit use the recording
  `get_chunking_config`. query/enrich/validate do not read tenant columns (Codex and the fact file agree).
- §5a-3 dataset-scoped `ForkGuard(kbIDs)`: the only caller is the rc3 route.

## Remaining risks (cap reached)

| risk | regression / pre-existing | operator decision |
|---|---|---|
| R2-1 frame carrier: wire-contract change on both sides | regression (the amendment leaves the carrier unnamed) | no: fix in the plan (top-level field + golden) |
| R2-2 writers of owner-row defaults (importer, L33 bootstrap) | regression | no: fix in the plan |
| R2-4 adapter scoping | regression | no |
| Tenants without a joined owner row or with several owner rows (`Take` without order) at migrate time; L36 already requires exactly one active owner row (docs/develop/go_lab_rebase_prompt.md:2288-2290) | pre-existing data shape that rc3's migrate makes load-bearing | **yes, if §8.6 lists any** |
| Option A itself (new lab Python seam surface) and the §5a-3 refusal vs support | design choice | **yes** (already named in the plan) |
| Maintenance window, irreversible column drops, DB-restore rollback | regression risk of deploy | **yes** (§9) |
| Fork-only `vision_retrieval_id`/`vision_rerank_id` tenant defaults absent from the lab schema | pre-existing lab gap | no (register candidate if a reader is ever reached) |

## Verdict
SHIP WITH FIXES. F1-F3 and F5-F8 are closed. F4 is closed in direction, but its plan text needs four corrections
before code: R2-1 (top-level frame field, two-sided contract), R2-2 (writer enumeration), R2-3 and R2-4. R2-5..R2-7 are amendments
that do not block. No round 3: the fixes are plan text the main session can verify against the cited lines.
