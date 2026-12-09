# Review: U10 enumeration r1 (`inputs/u10/enum_u10.md`), sol r1 (2026-12-09)

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.175.0, read-only, exit 0; both trees unchanged afterwards).
Each finding carries a STATUS line saying what the reviewing agent re-read itself and what rests on Codex alone. One reviewer-side finding was withdrawn.
Code: `/home/jo/rf/ragflow_go-wp17` a6ad1c9b9. Pre-merge tree: `/home/jo/rf/ragflow_go` 8db439348.

## Impact checked
| Command (from the wp17 worktree) | Result |
|---|---|
| `codegraph callers send --file internal/engine/qdrant/connector.go` | `request` (:80), `targets` (chunkstore_search.go:211), `ListCollections` (vision.go:49), `Ping` (docengine.go:71), test `u7itStore`. `request` has 21 callers in `internal/engine/qdrant`. Grep: there is no other `c.base` / `u.String()` use in the package, so every Qdrant HTTP error leaves through `send`. |
| `codegraph impact send --file …/connector.go` (Codex) | 56 affected symbols: chunk reads and writes, metadata, vision lifecycle, storage, health. |
| `codegraph callers GetDocumentImageForDocument`, `imageDocumentID` | handler through the service interface; `GetDocumentImage`; tests. |
| `codegraph callers BatchUpdateDocumentStatus` | batch-status handler through the interface; tests. |
| `codegraph callers GetDocumentFiltersByDatasetID`, `GetMetadataByKBs`, `SearchMetadata` | `ListDocuments`; `getDocumentMetadataFilter` / `applyDocumentMetadataFilter`; `SearchMetadataByKBs`, `FetchDocMetaByKB`, `MetadataService.SearchMetadata`. The lab router delegates to the bounded Qdrant engine. |
| `git show 085dc5e88 --stat` and hunks for the carrier files (handler/error.go, permission/response/errors.go, handler/{agent,agent_attachment,chunk,dataset,dataset_artifact,search}.go, service/{agent,agent_sessions,canvas_decode}.go, canvas/run_error.go, service/dataset/{crud,update,metadata}.go) | used for the §1 completeness check below |

## Findings

### F1: C1 carries filesystem paths, so the D6 fail state is hit
- UNIT: §2 C1, §5
- VERDICT: BLOCKER
- REASON: `StatusError.Error()` prints the Qdrant response body unchanged. In the pinned Qdrant (lab and prod run the same image digest, v1.19.0), a failed WAL segment rename on a `wait=true` write returns an error through the REST `status.error` body, and that error names both filesystem paths (`fs-err`, whose error text includes the paths). C1 crosses S1, S3 and S4, so it is a non-per-site class that carries a path. Under PLAN §7 U10 this sends D6 back to review. The finding stands whether or not host:port counts as a DSN.
- EVIDENCE: `internal/engine/qdrant/connector.go:47-48` (`"qdrant %s %s: HTTP %d: %s", …, e.Body`), `:120-121`; `wait=true` writes at `qdrant/docengine.go:593` and `qdrant/vision_lifecycle.go:235-236`; into S3 via `service/document/document_dataset_update.go:141-170, :195-196`. Upstream chain at qdrant@74f3e85b, which is v1.19.0 per the retained `docs/develop/audits/vision_critical_path_20261018/artifact_enrichment/p5/qdrant_src_v1.19.0/README.md`, the lab image's version: `lib/wal/src/lib.rs` rotation → `lib/wal/src/segment.rs:10, :576` (`use fs_err as fs`; `fs::rename(&self.path, &path)`) → `lib/shard/src/wal.rs:111, :263` (`WalError::WriteWalError(format!("{err:?}"))`) → `src/actix/helpers.rs` REST serialization.
- STATUS: VERIFIED locally that `Error()` prints the body verbatim, bounded only by `MaxResponseBytes` (64 MiB). §2's "no path" claim therefore has no support for this carrier. The reviewing agent read the WAL lines quoted above. The rotation step, the `fs-err` path text and the REST serialization were read by Codex only. No fault was injected in the lab, and the running container's version was not probed.
- SCOPE: §2 C1 and §5 judgment text; D6 goes back to review. Any later fix touches `connector.go` `StatusError` (for example, keep the status and a bounded, path-free summary in `Error()` and the full body only in the log). That design belongs to the D6 re-review, not to this enumeration.

### F2: R1 does not redact what it claims, and P1/P4 are red against R1 itself
- UNIT: §6 R1, P1-P4
- VERDICT: BLOCKER
- REASON: R1 keeps `urlErr.Err`, whose own text carries the address: `*net.OpError` prints `dial tcp <ip>:<port>: connect: connection refused`, and `*net.DNSError` prints the lookup name and the resolver. A body read failure (`io.ReadAll`, `connector.go:113-116`) returns a raw `*net.OpError` (`read tcp <local>-><qdrant ip:port>: …`) that R1 never maps. R1 also leaves the `StatusError` body (F1) untouched, and it drops `*url.Error` from the chain. Codex found no current caller that needs `errors.As(*url.Error)`; `errors.Is` on the cause and the deadline survive through `%w`.
- EVIDENCE: `connector.go:104-107` (`c.http.Do` error returned raw), `:113-116`, `:120-121`; Go `net/net.go` `OpError.Error`, `DNSError.Error`; `net/url/url.go` `Error`. With a closed `httptest` server the cause text contains `127.0.0.1:<port>`, so P1 ("neither host nor port") and P4 fail with R1 applied. P2's `u.String()` mutant and P3's two guard-drop mutants do turn their pins red. P2 has no cell for a path in the body.
- STATUS: VERIFIED: connector lines read; Go stdlib behaviour.
- SCOPE: §6 design and pin table after the D6 re-review. A shape that holds: a wrapper type whose `Error()` prints `qdrant <method> <path>: <cause class>` (timeout, refused, dns, reset, other, chosen with `errors.As`/`errors.Is`) and whose `Unwrap()` returns the original. Apply it to both the `Do` error and the body read, and add a P2 cell for the body.

### F3: Missing 085-opened sink: agent-session creation
- UNIT: §1
- VERDICT: CHANGE
- REASON: 085 replaced the fixed "Internal storage error while accessing the agent." with the cause, and the handler prints it without `mapAgentError`. Producers are upstream only: `authorize` → `CheckTenant` (no lab hunk), `resolveModelIdentity`, and the stub `authorizeModelMetadataReadEE`, which returns `errModelConfigUnavailable`. So this is a missing row with GORM text and no lab producer.
- EVIDENCE: pre-merge `service/agent_sessions.go:654` (fixed message); HEAD `service/agent_sessions.go:738-741`, `service/agent.go:2254-2262` (`validate Agent chat model: %w: %w`), `handler/agent.go:877-879`. The lab `runtimeModelFields` errors are wrapped in `errModelConfigUnavailable` and become fixed text at `agent.go:2258-2259`, so they do not reach the body.
- SCOPE: one new §1 row (upstream only; GORM text; no credential).
- STATUS: VERIFIED (all cited lines read; the lab `policy.go` hunk at :538-549 is gated to Dataset and Document kinds, so it does not reach this path).

### F4: S14 is not upstream-only: lab permission text reaches `ListDatasets`
- UNIT: §1 S14
- VERDICT: CHANGE
- REASON: the lab `policy.go` owner-membership hunk returns the DB error. `ResolveAccesses` propagates it, `ListDatasets` wraps it with the 085 `database operation failed: %w`, and the handler prints it. The pre-merge tree returned generic text.
- EVIDENCE: `permission/policy.go:538-543`, `service/dataset/crud.go:1099-1122`, `handler/dataset.go:219-221`; pre-merge `crud.go:975-991` (`ResolveAccess` failure → `errors.New("database operation failed")`).
- SCOPE: S14 row: add the producer, class C2.
- STATUS: VERIFIED.

### F5: S1/S3/S4 producer lists are incomplete
- UNIT: §1 S1, S3, S4
- VERDICT: CHANGE
- REASON: the lab router's fork-profile classification error (`fork profile classification: <GORM err>`) comes back before Qdrant is contacted, and it reaches S1 (`imageDocumentID`) and S3. S3 also has a separate profile lookup in the vision update. S4's content class omits the raw Qdrant `StatusError` body (F1).
- EVIDENCE: `engine/fork_qdrant_router.go:221-239` (`surfaceOfScope` returns the `forkprofile.Scope` error), `dao/fork_profile.go:578-580`; `service/document/document_artifact.go:166-174`; `forkrun/purge.go:347-356` (`fork profile of dataset %s: %w`); `engine/fork_qdrant_router.go:257-271` (`Search` calls `surfaceOfScope`); `qdrant/docengine.go:1026-1032` → `service/metadata.go:152-155` (`metadata search for tenant %s failed: %w`).
- SCOPE: the S1, S3 and S4 rows (class C2, and C1 body for S4).
- STATUS: VERIFIED.

### F6: The AddChunk precheck sink is open and belongs in §1, not §4
- UNIT: §1 / §4 (chunk.go)
- VERDICT: CHANGE
- REASON: the pre-merge handler masked server-class AddChunk errors as "Failed to add chunk". At HEAD the synchronous precheck goes through `respondCodedError`, which prints `err.Error()`, so the lab fork guard's `<GORM err>` reaches the body. §4 records the producer but files it under "sinks not open".
- EVIDENCE: pre-merge `handler/chunk.go:587-592, :650-656`; HEAD `handler/chunk.go:763-764`, `handler/common.go:56-66`, `service/chunk/chunk.go:2334-2344` (`forkChunkWriteCode` → CodeServerError for a failed profile read).
- SCOPE: move it to a §1 row (class C2); the background image-store errors stay in §4.
- STATUS: VERIFIED (`chunk.go:1952-1953` wraps the guard error as `addChunkError{code: forkChunkWriteCode(err), message: err.Error()}`).

Withdrawn on verification: a reviewer-side note that S19 missed the `parseJSONRequestObject` sinks. S19 already lists `dataset.go:441, :451`.

## Verified clean
- S2, S5, S6, S7, S10: the service, DAO and storage methods they call are unchanged from the tag. The storage `Get` paths are unchanged, and the lab storage hunks add only `ObjectSize` and remove `ObjExist`/`Move`. `GetDocumentStorageAddress` and `preparePreviewPresentation` carry no lab error text.
- S14's GORM wraps in `service/dataset/update.go` (transaction tail :540-620) are GORM-only, apart from F4.
- S16 and S17: the SSE string arm has no lab producer. The webhook trace still masks internal errors.
- X1-X5 were open in the pre-merge tree. The reviewing agent re-read `handler/dataset.go:942-944` (DeleteDatasets) and `:664-666` (UpdateDataset), `agent/tool/retrieval.go:228-240`, dify `forkScope` raw at `dify_retrieval_handler.go:267-269`, and the `check object key` texts at `file_folder.go:944, :951`. X3's canvas and webhook Kind-user path, X4's `forkquery/route/answers.go` repr frame, and X2's rename and status-only `UpdateChunks` rest on Codex and the traces.
- C1 request configuration: `NewClient` refuses userinfo, query and fragment (`connector.go:62`). The client sets only `Content-Type`, and there is no API-key field. `wait=true` is an operation flag.
- §2 C2 MySQL driver text: the driver puts no DSN in request-time errors (inferred, as the enumeration says).

## Verdict
**REVISE.** F1 hits the D6 fail state: C1 is a non-per-site class that carries filesystem paths. Under the fixed ruling, D6 goes back to review before any U10 code. F2 means §6 has to be redesigned in any case. F3-F6 are completeness fixes to §1; none adds a credential, DSN or path beyond F1.
