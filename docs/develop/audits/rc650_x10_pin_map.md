# RC-650 X10 pin map (lead, 2026-12-14, session 14b)

X10 (`rc650_fix_design_20261213.md` `### X10`, lines 684-715) is pins and statements only. Before writing new
pins, the lead mapped each X10 cell to the pins already on spike `430f89b305` (grep + read). The scheduler and the
status reader read no dataset profile, so a cell whose subject is the scheduler is covered by its kind-agnostic pin;
a fork-specific pin is needed only where a fork path produces the event.

| X10 cell | Statement | Covered by (READ) | New pin? |
|---|---|---|---|
| P10.1 `failed` × first parse: appended, stays `failed`, nothing claimed | N5 | `TestRC649T12CompletedDoesNotRearm` (`knowledge_compile/rc649_terminal_test.go:325-342`, both order impls): state `failed`, backlog appended after the failed head, `Claim` not acquired. The fork producer of that `doc_completed` is X5's staging (`TestRC650X5P55_CompileAfterTheRun`, `service/rc650_x5_test.go:180`) | no |
| P10.2 same × retry route: re-armed, claimed | N5 | `TestRC649T14RetryRearms` (`:372-400`): pending, attempts 0, error kept, claim takes `[del1, d2/doc_completed]` | no |
| P10.3 `failed` × re-parse of a compiled document: `doc_deleted` re-arms | N5, D3 | `TestRC649T11UserEventRearms` (`:301-322`, deleted/enabled/disabled) for the scheduler; the fork producer (re-parse publishes `doc_deleted` with the stored variants) is X7's `TestRC650X7P71_ReparseClearsBothStores` (`service/document/rc650_x7_qdrant_integration_test.go:471`) | no (confirmed: P71 asserts `doc-1/doc_deleted/tree,wiki`, `:489`) |
| P10.4 kind-filtered status of a `failed` dataset | F39 | `TestRC649T21FailedStatusKeepsBacklogThenIdleForEmptyKind` (`service/dataset/compilation_status_test.go:189`); code `compilation_status.go:87-93` | no |
| P10.5 publish failure after DONE: logged, nothing retried | `PUBLISH-LOST` (RC-649 U7) | none found: `publishPendingCompileEvent` (`ingestion_service.go:1693-1706`) deletes the staged event before publishing and only warns on error; no test drives a failing `PublishCompleted` | **yes**, done 14r: `TestRC650X10P105_PublishFailureIsLoggedNotRetried` (`service/rc650_x10_test.go`) |
| STOPPED and DONE-gate cells publish nothing | RC-654 pattern | X5's P5.7 (design) is implemented as `TestRC650X5P59_DiscardAndStaleDelete` (`service/rc650_x5_test.go:259-305`): subtests "A1c user cancel" (STOPPED) and "A3 settled to another terminal status" (STOPPED after the compile) assert `published() == 0` | no (confirmed) |
| `COMPILE-FAILED` stages nothing; a re-parse then leaves `[doc_deleted]` only | Trigger | X5: `compiled = ForkCompileResult{}` on `CompileErr` before staging (`fork_document.go:309-313`); `TestRC650X5P55_CompileAfterTheRun` asserts `COMPILE-FAILED` logged and 0 publishes (`service/rc650_x5_test.go:206-212`) | no (confirmed) |

## The X10 unit

One new pin `TestRC650X10P105_PublishFailureIsLoggedNotRetried` in `internal/ingestion/service`: a staged event, a
scheduler whose publish fails; after `publishPendingCompileEvent` the staged map has no entry for the task, the warn
names the document, and a second call publishes nothing (the residual pinned, so a later durable publish flips it).
Both by-name confirmations hold (lead READ). No production change.

**Done (14r).** The pin drives `runTask`'s DONE branch rather than calling `publishPendingCompileEvent` alone, so the
call site is covered too. The publisher refuses every event. The pin asserts that the task stays `COMPLETED`, that
exactly one publish is attempted and that it is `doc_completed` for the document, that the staged slot is empty, and
that exactly one warning names the document and the error. A second `publishPendingCompileEvent` pass attempts
nothing.

Four mutants were overlaid read-only on `ingestion_service.go` and run against the final pin. All four are killed:

| Mutant | Fails with |
|---|---|
| Retry on error | attempts 2 |
| Re-stage on error | slot held |
| Dropped warning | no matching warning |
| `PublishDeleted` in place of `PublishCompleted` | `doc_deleted/doc-1` |

The package `./internal/ingestion/service/...` is ok. The Terra review (round 1) returned SHIP. Its finding 2 (the
event identity was not asserted) is applied. Its finding 1 is not fixed: the logger cleanup does not restore the
`atomicLevel` or `Sugar` globals that `InitLogger` replaces. The X5 fixture (`rc650_x5_test.go:117`) has the same
pattern, and no test in the package reads either global.
