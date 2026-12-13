# RC-650 enumeration delta review, round 1 (Codex gpt-6.1-terra, high)

Reviewer: codex gpt-6.1-terra, reasoning high (profile: default). Read-only; `git status` unchanged after the run.
Scope: `docs/develop/audits/rc650_enumeration_delta_20261213.md` at HEAD `675166aeee` (= code of `c671e7a7af` + this doc).
Each Codex finding below was re-read against the code by the agent; verdicts adjusted where noted.

## Impact checked

`codegraph callers` (CLI) on every symbol below; grep only for literals.

| Symbol | Production callers |
|---|---|
| `publishRevertedStatus` | `revertStatusToggle` |
| `revertStatusToggle` | `updateDocumentStatusOnly` (`document_parse.go:1138`, `:1145`), `BatchUpdateDocumentStatus` (`document_dataset_update.go:134`, `:144`, `:165`) |
| `publishPendingCompileEvent` | `runTask` (DONE only, `ingestion_service.go:1116-1120`) |
| `stagePendingCompileEvent` | `defaultRunDocumentTask`, `runForkDocument` |
| `clearParseResults` | `StartParseDocuments`, `clearDocumentParseResults` |
| `documentKnowledgeCompileTypes` | `clearParseResults`, `deleteDocumentFull`, `RemoveDocumentKeepFile`, `publishKnowledgeCompileStatusChange` |
| `deleteDocEngineData` | `deleteDocumentFull`, `RemoveDocumentKeepFile` |
| `deleteDocumentCompiledChunks` | `clearParseResults` |
| `compileDirtyWikiDocument` | callback installed by `init` (`SetWikiDirtyCompiler`), run by `processWikiDirty` |
| `replaceDirtyWikiProducts` | `compileDirtyWikiDocument` |
| `processWikiDirty` | `runWikiDirtyWorker` |
| `rearmsFailed` | `publishEntry` (MySQL and fake scheduler) |
| `publishEntry` | the scheduler's `Publish` |
| `selectWikiPagesForMerge`, `removeNavLocked` | `processBatch` |
| `LoadDocProductsByDocs` | `prepareWikiContributionDiff`, recovery method value (`consumer.go:630`), baseline rebuild |
| `updateDocumentChunkAvailability` | `revertStatusToggle`, `updateDocumentStatusOnly`, `BatchUpdateDocumentStatus` |
| `resetForkDocument` (agent) | callees `resetDocumentTasks`, `releaseDocumentCounters` only; no compiled-row pass |

## Findings

### D1
- UNIT: §2 U5 fold (lifecycle cells)
- VERDICT: MAJOR
- REASON: the fold drops the review's separate "PATCH reset" cell: the fork settings PATCH `Reset` runs `guard.Purge()` then `resetForkDocument` (tasks and counters only), never `clearParseResults`, so it neither reads variants, publishes `doc_deleted`, nor deletes compiled rows; under X a binding change (template group triggers a reset by config alone) leaves the old compile rows in the compile store with no retraction, and the delta states no requirement for it.
- EVIDENCE: `internal/service/document/fork_document_update.go:396-420` (`Reset`), `:494` (`resetForkDocument`; `codegraph callees`: `resetDocumentTasks`, `releaseDocumentCounters`); review `rc650_enumeration_review_sol_r1.md:135-136`, `:145-146` ("Separate cells: ... PATCH reset"; "compiled document x binding cleared or zero-output compile"); delta `:146` lists only re-parse and both delete paths.
- SCOPE: delta §2 U5 row, N3, §5 item 1: carry the PATCH-reset cell and the review's "binding cleared / zero-output compile" pin. VERIFIED.

### D2
- UNIT: §2 U5 / N3 / §5.1 site list
- VERDICT: MINOR (Codex: MAJOR; downgraded because U5's general sentence "every per-document cleanup pass that touches compiled rows" covers it and §3(a) step 7 names the pass)
- REASON: the explicit pass list omits `deleteDocumentGeneratedChunks` (`{doc_id, kb_id, available_int: 0}`), which removes the document's hidden rows, including staged wiki rows and the hidden `nav_doc` leaf that NavService writes; under X those live in the compile store, so a design that routes only the listed passes leaves them behind.
- EVIDENCE: `internal/service/document/document_parse.go:533`; `internal/service/document/wiki_refresh.go:239-262` (comment on `deleteDocumentCompiledChunks`: nav_doc removed by the `available_int 0` delete); `internal/service/nlp/datasetnav.go:37-38` (nav rows `available_int=0`).
- SCOPE: name the pass in U5, N3 and §5 item 1. VERIFIED.

### D3
- UNIT: N5, §2 U7 pin, §3(a) closing paragraph
- VERDICT: MINOR (Codex: MAJOR; downgraded: N5 is a design note, the scheduler fact itself is right)
- REASON: the "failed x new parse (no re-arm)" pin and N5 hold for a first parse only; a re-parse of a document with stored variants publishes `doc_deleted` from `clearParseResults` before its run, and `doc_deleted` re-arms a failed dataset. Conversely §3(a)'s "a re-parse puts [doc_deleted, doc_completed]" holds only with stored variants and a DONE settle.
- EVIDENCE: `internal/service/document/document_parse.go:521-528`; `internal/ingestion/knowledge_compile/scheduler.go:70-79`; `internal/ingestion/service/ingestion_service.go:1116-1120`.
- SCOPE: split the pin (first parse: no re-arm; re-parse of a compiled document: re-armed by `doc_deleted`); qualify §3(a)'s event pair. VERIFIED.

### D4
- UNIT: N3 wording
- VERDICT: NIT
- REASON: N3 says the re-parse and delete passes are gated on `ChunkStoreExists`; only `clearParseResults` has that gate, `deleteDocEngineData` bumps and sweeps unconditionally.
- EVIDENCE: grep `ChunkStoreExists` in `internal/service/document/` (non-test): `document_parse.go:510` and the rename path `document_dataset_update.go:1175` only; `document_crud.go:629-679`.
- SCOPE: N3 REASON sentence. VERIFIED.

### D5
- UNIT: F21 wording
- VERDICT: NIT (Codex: MINOR)
- REASON: the revision/state/owner check runs inside the transaction and `PublishCompleted` runs after it commits, so the publish requires the check to have passed, not that it still holds at publish time; the row's claim is accurate in substance.
- EVIDENCE: `internal/ingestion/task/knowledge_compiler_wiring.go:421-456`.
- SCOPE: F21 wording only. VERIFIED.

### D6
- UNIT: §5 site list (rename of a compiled fork document)
- VERDICT: MINOR, SUSPECTED (agent, not from Codex; not traced into prod behaviour)
- REASON: the fork rename is SQL-only when the document has no points in the tenant text collection and refused when it has; under X compiled rows in the compile store carry `docnm_kwd` and would keep the old name, a site neither the enumeration nor the delta lists.
- EVIDENCE: `internal/service/document/document_dataset_update.go:1023-1050` (`checkRename`), `:1161` (`sqlOnly` skips the engine update); grep `rename|docnm` over the three RC-650 docs: 0 hits.
- SCOPE: §5 item 1 (or an explicit "out" with prod's behaviour as the reason).

### Codex finding killed
- N2 "other documents' events can re-arm": in a fork dataset today no document has variants, so other toggles publish nothing (`knowledge_compile_status.go:44-46`) and deletes publish no `doc_deleted` with an empty snapshot (`document_crud.go:651`); N2's "only another corrective event or the retry route" holds at HEAD.

## Verified clean

- CHANGED/GONE rows F18, F19, F26, F28, F30, F32, F38, F40, F42, F43, F51: verdicts and cites hold (Codex; F18, F30, F43 also re-read by the agent: `ingestion_service.go:1116-1120`, `consumer.go:917-923`, `:1052-1061`, `:1423-1440`; commits `0c5e079cf6`, `e6293b4e2b` match).
- §3(b), §3(c), §3(d) refusal paths: `knowledge_compiler_wiring.go:276-294`; `consumer.go:801-847`; `reader.go:282-284`, `:331-338` with `docengine.go:353-376` (a `{doc_id, exists}` filter has two keys without `kb_id`: refused).
- N2 path and attribution: `git show 9c04d6159f` adds `publishRevertedStatus` with nil variants and no engine read; before it the only status publish was `publishKnowledgeCompileStatusChange` (variant lookup, empty returns); `PublishEnabled`/`PublishDisabled` do not drop nil variants (`event.go:137-155`); reached from both toggle writers.
- N3 core requirement and N5 scheduler fact (`rearmsFailed` excludes `doc_completed`).
- Not re-checked: F24 per-site verdicts, F52, the p1 cites, runtime state (as the delta itself states).

## Verdict

APPROVE WITH CHANGES (Codex said REVISE; after verification the fact table and §3 answers hold, and the changes are to the §2 U5 fold, N3/N5 and §5: D1 MAJOR, D2/D3/D6 MINOR, D4/D5 NIT). No tests run.
