# kc review r1 — commit 28d13266c (final)
Reviewer: codex gpt-6.2-sol (profile: default), findings verified in-model.

## Impact checked
codegraph CLI callers/callees/impact (index pre-dates commit) + source reads:
- InitializePublisher: sole caller was NewDocumentService, now main (ragflow_server.go:744).
- NewDocumentService: 12 non-test callers; only cmd/repair_linked_files.go:24 runs in a mode that exits before InitMessageQueue (ragflow_server.go:709-713); RepairLinkedFiles callees reach no Publish*.
- PublishDeleted: document_crud.go:529, document_parse.go:503, admin/user_delete.go:193 (nil variants -> no-op, event.go:124).
- PublishEnabled/Disabled: knowledge_compile_status.go:48/50.
- PublishCompleted: ingestion_service.go:1387, task/knowledge_compiler_wiring.go:391 (ingestor, after Provision).
- SetScheduler: Provision (service.go:175, only on success), InitializePublisher, debug_test.go:345, publisher_init_test.go:17.
- Early exits: deepdoc :663 (before InitDB), migrate :688, fork-abstain :704 (forkeval/abstain imports no document/knowledge_compile), repair :709.
- Other main packages (tools/*, internal/ingestion/task/tool, internal/pyvalue): no import of document/chunk/handler/api/syncer/admin/knowledge_compile.
- Before install: only signal goroutine, RegisterNativeDeepDoc, doc engine/kvrocks/storage/MQ init; no document mutations possible (HTTP servers start after :763).
- newScheduler passive (scheduler.go:164); InitMessageQueue errors unless MQ non-nil (global.go:130-149).
- Tests: no test asserts publication via a constructor-installed publisher.

## Findings
F1 Low (codex: Medium) pin gap cmd/knowledge_compile_wiring_test.go:31-56 — lexical order + count only; survives defer, mode-conditional, closure, nil args, StartServer moved above.
F2 Low pin gap internal/service/document/publisher_init_test.go:14-25 — no MQ installed; constructor mutant guarded on MQ != nil survives.

## Verdict: SHIP WITH FIXES (pins only; runtime wiring correct)
