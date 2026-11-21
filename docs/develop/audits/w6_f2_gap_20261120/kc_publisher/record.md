# knowledge_compile publisher installed once in main (deployed 2026-11-21)

Operator decision 2026-11-21 ("Yes fix it"), after the G9 record surfaced the trap. Branch `lab/kc-publisher-init`
(`28d13266c`, `7b86f2cf4`), merged as `caaf454d9`. Review: gpt-6.2-sol r1, SHIP WITH FIXES; F1 and F2 were both
pin-only and are applied.

## Defect (lab Go, upstream origin `2d1575867`; not in prod, whose fork is Python)

- `document.NewDocumentService()` called `knowledge_compile.InitializePublisher(dao.DB, …)`. The install is
  first-wins and process-wide, so the first of 12 constructor call sites decided which database every document
  lifecycle event went to.
- In the server that was the real database only because of call order.
- In tests, the first constructor bound one test's sqlite database for the whole package. A later test
  (`TestClearDocumentParseResultsClearsCountersTasksAndChunks`) then failed on `no such table:
  knowledge_compile_docs`; G9 hit this.
- Two tests already worked around it (`isolateKnowledgeCompilePublisher`, `file2document_copy_test.go:83`).

## Fix

- `main` (`cmd/ragflow_server.go`) installs the publisher once, right after `dao.InitDB` and
  `engine.InitMessageQueue`, before `server.StartServer` and every mode.
- The ingestor still replaces it through `knowledge_compile.Provision`.
- The constructor has no global side effect any more.
- The dead workarounds were removed.
- Reach (review Impact checked):
  - api and syncer publish exactly as before.
  - admin now holds a publisher; its only publish call (`user_delete.go:193`) passes nil variants, so it is a no-op.
  - The repair, migrate, fork-abstain and deepdoc modes exit before the install and have no publish path.

## Pins and gates (`gates/`)

- `TestNewDocumentServiceInstallsNoPublisher` runs with a database and a queue present.
- `TestMainInstallsKnowledgeCompilePublisherAfterQueue` reads `main`'s AST and requires:
  - one plain top-level statement on `(dao.DB, engine.GetMessageQueueEngine())`;
  - after `InitDB` and `InitMessageQueue`;
  - before `StartServer` and the four mode runs.
- Mutants K1, K1b and K2-K7 each fail their pin (`gates/mutants.txt`). They cover:
  - an install in the constructor, plain and conditional;
  - the install missing, before the queue, deferred, inside an `if`, with nil arguments, or after `StartServer`.
- `go-lab-test.sh` passes on 22 packages: cmd, service/document, handler, knowledge_compile, ingestion/task, admin,
  ingestion/service, syncer/..., service/chunk, server/api, service/... (16).

## Deploy (lab)

- **Preflight:** 0 enrichment rows, 0 active ingestion tasks. The 3 in-flight `task` rows are idle
  `visual_graph_due` markers from 11-09 and 11-16.
- **Binary:** `81d4eca3d0a0cd9c`, built from `caaf454d9` (root `build-u2adm`, LLD 20.1.8). Every mode's help exits 1
  with usage.
- **Install:** backup `ragflow_server.pre-kcpub-20261121T101908` (`f9e6361f`), then write-and-rename. api, ingestor
  and admin were recreated and all run `81d4eca3`, with 0 restarts.
- **Checks:**
  - version 200;
  - retrieval smoke 3/3, 30 chunks each (`deploy_retrieval_smoke.txt`);
  - G9 list smoke re-run as a regression check, 17/17 (`g9_regression.out`);
  - log scan since 10:19Z: api 91, ingestor 53 and admin 38 lines, with 0 drift/traceback/panic and 0 errors.
- **Not observed live:** an actual lifecycle publish. That needs a document delete or a parse clear with compiled
  variants; the AST pin and the constructor pin cover the wiring.
