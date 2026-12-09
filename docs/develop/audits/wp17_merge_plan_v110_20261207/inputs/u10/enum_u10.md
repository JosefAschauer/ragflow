# U10 enumeration: lab-written error values behind the `085dc5e88` body sinks (2026-12-09, lead; r2)

**r2 (sol r1 dispositions, `review_enum_dispositions_r1.md`):**
- F1: C1 can carry Qdrant-container filesystem paths in the `StatusError` body. **The fail state is hit and D6
  goes back to review. No U10 code.**
- F2: R1 is withdrawn.
- F3-F6: rows S20 and S21 are added, and S1, S3, S4 and S14 are amended. Changed parts are marked "(r2)".

Tree: `wp17/merge-v110` at `a6ad1c9b9` (U4 closed), worktree `/home/jo/rf/ragflow_go-wp17`. CodeGraph index synced
to that HEAD this session. Rulings: PLAN §1 row D6 (line 72), §7 row U10 (line 339). This is the enumeration
deliverable only; no code is written before its review.

Evidence files in this folder:
- `plus_check.txt` is every non-test `+` line of `085dc5e88`, checked with `git grep -F` at HEAD.
- `trace_g1.md` covers the document and chunk sinks, `trace_g2.md` the service wraps and other handler sinks, and
  `trace_g3.md` the recovery, stream and cross-sink classes.
- The traces were done by sonnet explorers against the brief `brief_common.md`. The lead re-read the load-bearing
  lines that are marked "(lead)".

## 0. Scope and method

**Sinks** are the response-body writes that `085dc5e88` opened (generic text → `err.Error()`, `%v`, `%w`), as they
stand at HEAD:
- 200 of the commit's added lines are present at HEAD and 27 are not (`plus_check.txt`).
- §4 covers the absent ones.

**Sources** are error values that lab hunks create or wrap (`git diff v1.1.0 HEAD`):
- 1698 lab-added `fmt.Errorf|errors.New|panic(` lines were extracted from that diff.
- Each lab producer is counted only along a call path from a sink in api mode, crossing interfaces by their
  implementations (doc engine, storage, permission).

**Classes** follow PLAN D6: credential, DSN, filesystem path. Also recorded: URL (userinfo or query vs host
only), secret or token, subprocess stderr, storage bucket and key, identifiers, and user input.

Fact (lead): `085dc5e88` is an ancestor of `v1.1.0`, so every error text it added is upstream text at HEAD. A lab
value reaches its sinks only by being wrapped (`%w`), printed (`%v`), or returned raw from a lab producer.

## 1. Sink table (HEAD) and the lab producers that reach each sink

| # | Sink (HEAD) | Opened by 085 | Lab producers reachable | Content class | Evidence |
|---|---|---|---|---|---|
| S1 | `handler/document.go:212, :227, :237` "Image not found: "+err | yes | Lab Qdrant engine via `imageDocumentID` "find document image: %w" (`document_artifact.go:174`). The `/image/:image_id` route masks the first call (`:56-57`), but the second call inside `GetDocumentImageForDocument` (`:87`) is raw. Lab permission `policy.go:538-548` "permission: load tenant membership: <DB err>". Fork-profile datasets: `unsupported: search filter map[img_id:…]` (`docengine.go:367-368`). (r2) Router `fork profile classification: <GORM>` (`fork_qdrant_router.go:221-239`, `:257-271`) | URL host only; collection and tenant ids; **Qdrant response body: third-party text, can hold fs paths (r2)**; DB driver text; path-param input | g1 D1, sol F5 |
| S2 | `document.go:328` preview | yes | none (service, DAO and storage `Get` identical to the tag) | upstream only | g1 D2 |
| S3 | `document.go:575` `BatchUpdateDocumentStatus` → `partial failure: %v` of the per-document result map (`document_dataset_update.go:95`, `:196`) | yes (was "Partial failure") | `Document store update failed: <Qdrant err>` (`:141-154`). Lab `Vision availability update failed: <collection>: <client err>` (`:163-170` → `vision_lifecycle.go:236`) (lead). Lab revert suffix (`:134`, `:151`, `:165` → `revertStatusToggle` `:225`, `:244`, `:251`). `result` itself is not in the body (`RespondError`, data nil, `response.go:56-58`). (r2) Router `fork profile classification: <GORM>`; `fork profile of dataset %s: %w` (`forkrun/purge.go:353-356`) | URL host only (with `?wait=true`); collection names; **Qdrant response body: third-party text, can hold fs paths (r2)**; DB driver text | g1 D3, g2 B11, sol F5 |
| S4 | `document.go:623` document filters | yes | lab Qdrant `SearchMetadata` (`docengine.go:990-1050`) via `GetDocumentFiltersByDatasetID` / `GetMetadataByKBs` (r2: `docengine.go:1026-1032` → `service/metadata.go:152-155`) | URL host only; tenant id; **Qdrant response body (r2)** | g1 D4, sol F5 |
| S5 | `document.go:652`, `:836` list and metadata-filter ids | yes | none (GORM, DAO bodies identical to the tag) | upstream only | g1 D4 |
| S6 | `document.go:1334` download | yes | none | upstream only | g1 D5 |
| S7 | `handler/api_token.go:44, :80, :107` | yes | none | upstream only | g2 A1 |
| S8 | `handler/system.go:80, :112` | yes | none; both errors are unreachable at HEAD (`stub.go:120`; `GetVersion` returns nil) | none | g2 A2 |
| S9 | `handler/user.go:117, :182, :262` auth token | yes | none | upstream only | g2 A3 |
| S10 | `dify_retrieval_handler.go:256` | yes | none (`GetKnowledgebaseByID` is upstream) | upstream only | g2 A4 |
| S11 | `handler/memory.go:442` | yes | lab Qdrant `ErrUnsupported` with fixed text (`qdrant contract operation unsupported: retrieval search (…)`) | fixed text | g2 A5 |
| S12 | `handler/skill_search.go:273` | yes | lab Qdrant `… : DeleteDocument` with fixed text | fixed text | g2 A6 |
| S13 | `handler/chat_audio.go:177` TTS | yes | none (drivers are upstream) | upstream only | g2 A7 |
| S14 | `%w` wraps in `service/{chat,chat_session,connector,bot,mcp,memory,model_service,user}.go`, `service/dataset/{ingestion,metadata,tags,update,crud}.go`, `service/document/file2document.go`, `service/file/file_folder.go`, printed by older `RespondError(c, code, err.Error())` sites | yes (the wraps) | Each wraps a GORM error from a DAO body identical to the tag, **except (r2) `ListDatasets` `database operation failed: %w` (`crud.go:1099-1122` → `handler/dataset.go:219-221`), which carries the lab permission DB error (`policy.go:538-543`); the pre-merge tree masked it (`crud.go:975-991`)**. `GetDataset` already redacts `CodeServerError` (`handler/dataset.go:405-409`) | upstream only, except `ListDatasets`: C2 (r2) | g2 B1-B14, sol F4 |
| S15 | `service/document/document_dataset_update.go:1115` (rename) and `document_parse.go:1086` (status-only) wraps | yes (the wraps) | the wrap is GORM. The Qdrant `UpdateChunks` errors next to it return **raw** through a sink that was already open (§3) | GORM: upstream only | g2 B11 |
| S16 | `bot_completion.go:218-223` `WriteChatbotRunEvent` string arm | yes | upstream code. Real error events are JSON (`canvas/runner.go:377`); only `NewInternalRunError` causes are masked (`run_error.go:51`) | see §3 X3 | g3 S1 |
| S17 | `agent_webhook.go:825-841` `appendWebhookRunTrace` masking (sanitize removed) | yes | The interrupted and finished traces pass through the same mask, so masking is unchanged for Kind internal (`:856-863`). Kind user or empty errors are stored raw, as before | unchanged | g3 S2 |
| S18 | api `gin.CustomRecovery` `fmt.Sprint(recovered)` (`server/api/server.go:290-295`, before `r.Setup` `:298`). Admin: same at `internal/admin/server.go:64` | yes | Lab explicit `panic(`: four run at package init only (`text_layer_space.go:55`, `:62`, `:66`, `labdata/statements.go:95`). One is request-reachable: `route/pyjson.go:91`, which prints a Go type name. No lab route installs its own recover | type name only | g3 R |
| S20 (r2) | `handler/agent.go:877-879` `CreateAgentSession` prints the model-validation cause (`agent_sessions.go:738-741`; pre-merge `:654` was fixed text) | yes | none (lab `policy.go` hunk is Dataset/Document only) | upstream only | sol F3 |
| S21 (r2) | `handler/chunk.go:763-764` `PrecheckAddChunk` → `respondCodedError` (`handler/common.go:56-66`, no redaction); pre-merge masked it as "Failed to add chunk" | yes | lab `refuseForkChunkWrite` (`chunk.go:2334-2344`): `fork guard: <GORM err>` | C2 | sol F6 |
| S19 | bind-error sinks (`ShouldBind*` + `err.Error()`): `admin/handler.go` ×9, `api_token.go:69`, `chat_audio.go:243`, `chat_recommendation.go:49`, `connector.go:419`, `:456`, `dataset.go:441`, `:451`, `dify_retrieval_handler.go:214`, `:236`, `memory.go:500`, `search.go:363`, `system.go:151` | yes | none: the lab changed none of these handlers (`git diff --stat v1.1.0 HEAD` is empty for them) | user input | lead |

## 2. Classes found among lab producers that reach a sink 085 opened

**C1, lab Qdrant client** (`engine/qdrant/connector.go`; the lab engine behind `forkQdrantRouter`,
`backends_default.go:75-84`; neither exists at the tag). It reaches S1, S3 and S4, and through §3 it also reaches
sinks that were already open.
- Content: `send` returns the `http.Do` error raw (`:111`). That is a `*url.Error` whose text is
  `<Method> "http://<qdrant-host:port>/collections/<name>/…": <dial/IO error>`.
- `StatusError` (`:47`) prints method, path, status and the Qdrant response body.
- `NewClient` refuses userinfo, query and fragment (`:62`). The client sets only `Content-Type`. `QdrantConfig` has
  URL, Host, HTTPPort, HTTPS and Timeout, and no key field (`doc_engine_config.go:103`) (g3 C1).
- ~~r1: "No credential, DSN, filesystem path or stderr."~~ **(r2) Superseded.** The request side carries no
  credential. The reply side prints server-supplied text verbatim, bounded only in size (64 MiB, `:118`):
  - `StatusError` body (`:47-48`);
  - `Qdrant status %q` (`:131`);
  - `Qdrant operation did not complete: %s` of `envelope.Result` (`:151`).

  The lab cannot bound that content, so **third-party response text** is a class of its own. It also carries internal
  topology: the Qdrant host, port and collection names (tenant and dataset ids).

(r2, sol F1, F5) **C1 carries filesystem paths.** The `StatusError` body is Qdrant's REST error text. A failure in a
`wait=true` write (`qdrant/docengine.go:593`, `vision_lifecycle.go:235`) can carry `fs_err` path text from the
Qdrant v1.19.0 WAL/segment code. That text names paths inside the Qdrant container. The REST-body step is PLAUSIBLE,
from the reviewer's source reading, and was not fault-injected. Further producers on S1, S3 and S4 (r2):
- the router's `fork profile classification: <GORM>` (`fork_qdrant_router.go:221-239`, `:257-271`), on S1 and S3;
- `fork profile of dataset %s: %w` (`forkrun/purge.go:353-356`), on S3;
- S4 also carries the C1 body (`qdrant/docengine.go:1026-1032` → `service/metadata.go:152-155`).

S14 (r2, sol F4): `ListDatasets` `database operation failed: %w` (`crud.go:1099-1122` → `handler/dataset.go:219-221`)
carries the lab permission DB error from `policy.go:538-543`. The pre-merge tree masked it (`crud.go:975-991`).

**C2, identifiers and DB driver text**, from lab permission and fork-guard code. No credential: the MySQL driver
text is INFERRED to carry no DSN (driver source not read).

**Not found** on any sink that 085 opened:
- lab storage text: `ObjectSize`'s only callers are in `forkrun/admit.go`;
- sidecar text: `visioncanonical` is a subprocess transport, and `ProcessError` prints a regex-bounded code only
  (`caller.go:133`);
- `fork_sidecar_config.go` text: startup only (g3 C2-C4).

## 3. Excluded: already-open sinks and persisted text (not U10, recorded)

Lab values do reach bodies through sinks that 085 did not open. Each was open in the pre-merge lab tree.

| # | Path | Content | Evidence |
|---|---|---|---|
| X1 | `DeleteDatasets` (`handler/dataset.go:892-894`) prints the lab `deleteDataset` texts (`crud.go:574-770`): `remove object %s/%s`, `remove document <name (id)> …`, Qdrant drop, visual-graph wipe | storage bucket and key; document names; C1 | g2 §7. The pre-merge lab has the same raw sink at main checkout `handler/dataset.go:944` (lead) |
| X2 | Raw Qdrant `UpdateChunks` on document rename and status-only updates; `UpdateDataset` pagerank (`update.go:619-621` → `dataset.go:616-619`); `MoveFiles` lab texts `check object key %s: %w` | C1; object keys | g2 §8 |
| X3 | Agent retrieval tool copies `err.Error()` into its stub JSON (`agent/tool/retrieval.go:234-238`, lab-changed file; `085` does not touch `agent/tool`) (lead). Kind user errors go raw into canvas events and the webhook trace (`handler/agent.go:1605-1613`) | C1, fork route errors | g3 S1, S2 |
| X4 | Fork `/retrieval` and the dify fork path print the Python worker's `repr(error)` (`route/answers.go:159`, lead-read; dify `:482`), which mirrors the fork's `server_error_response` wire contract. Dify `forkScope` `:285` prints `fork profile classification: %w` | unbounded Python exception text | g2 §4, g3 §4 |
| X5 | Ingestion progress messages persisted and served in success bodies | n/a (not an error body) | scope rule |

X1-X4 are pre-existing lab exposure, not D6 consequences. If the operator wants them handled, they go to the bug
register as a candidate RC (the worker repr in X4 is the only unbounded one), not into U10.

**Upstream-only observation for the operator:** `UserService.LoginByEmail` "fail to crypt password: %w" (085)
wraps `common.DecryptPassword` → `LoadPrivateKey`, whose error names the key file path
(`common/password.go:205` "failed to read private key file %s"). It is printed at `handler/user.go:237`. This is
upstream code adopted by D6, not lab-written.

## 4. 085 lines absent at HEAD (sinks not open)

- **`handler/file_commit.go`:** the lab keeps "Commit not found" and "%s folder not found" (`:106`, `:381`, `:396`).
  The file is absent at the tag (+697/-0).
- **`internal/server/admin/server.go`:** does not exist at HEAD. The admin recovery lives in
  `internal/admin/server.go:64` (S18).
- **`service/chunk/chunk.go`:**
  - "Failed to remove chunk image" is generic at HEAD (`:1756`).
  - The two "Failed to store chunk image: " sites exist with `storeErr` (`:1634`, `:2216`), but `AddChunk` and
    `UpdateChunk` run in the background and only log (`handler/chunk.go:604`, `:776`). They are not body sinks.
  - (r2: this sink is OPEN; it is row S21 in §1, sol F6.) `addChunkResponseMessage` no longer exists.
    `PrecheckAddChunk` errors go through `respondCodedError`
    (`handler/common.go:56-66`), which does not redact: lab `refuseForkChunkWrite` (`chunk.go:2334`) gives a static
    refusal, or `fork guard: <GORM err>` (C2).
- **`deleteDataset` wraps:** the lab rewrote `deleteDataset`, so they are absent (see X1).
- **`storage_common.go` `IsNotFound`:** has a different form at HEAD. `agent_attachment.go:95` still calls
  `storage.IsNotFound`.
- **`agent_webhook.go` `ev.Data = mustJSON(payload)`:** the mask survives in a different form at `:829-832`.

## 5. D6 fail-state check (PLAN §7 U10: "a non-per-site class sends D6 back to review")

**(r2) Result: HIT.** C1 can carry filesystem paths to S1, S3 and S4 (sol F1), so D6 goes back to review. The
r1 text below is kept as the record of the r1 judgment, which is superseded. §6 is withdrawn (sol F2). The
re-review input is in `review_enum_dispositions_r1.md`.

- **Recovery (S18):** it is a central sink, but no lab-written panic value carries a credential, DSN, path or
  secret. **Not a secret-bearing class.**
- **C1 Qdrant:** it is the only lab class that crosses several opened sinks (S1, S3, S4, plus X1-X3). It carries
  **no credential, DSN or path**. What it does carry is internal topology: the Qdrant host and port, and collection
  names. Under D6's stated criteria it is **not secret-bearing**, so the fail state is **not hit**. This is the one
  judgment for review: if host:port counts as a DSN, C1 is a non-per-site class and D6 goes back to review.

## 6. Proposed U10 code — WITHDRAWN in r2 (sol F2: R1 leaves the address in `*net.OpError` and does not cover the body read or the `StatusError` body)

Recommendation: **one source-side site, not per-sink edits.**
- **R1:** in `engine/qdrant/connector.go` `send`, map a `*url.Error` from `c.http.Do` to
  `fmt.Errorf("qdrant %s %s: %w", method, <path only>, urlErr.Err)`. This drops the scheme, host and port while
  keeping the operation, the path (collection) and the transport cause. It follows upstream's own GCS precedent in
  `085dc5e88` (`storage/gcs.go` `Put`, which wraps `transportErr.Op` + `transportErr.Err`). It covers S1, S3, S4 and
  X1-X3 at once, and changes no wire code.
  - `errors.Is` on the cause still works: the wrap keeps `urlErr.Err`.
  - Callers that test `*url.Error` or `net.Error` (lead grep, non-test `internal/`):
    - `syncer/connector/slack.go:447`, `syncer/transient_error.go:69`, `service/web_search_provider.go:493` and
      `ingestion/task/embedder.go:694` sit on their own HTTP clients, not on engine errors.
    - `ingestion/forkrun/enrich_failure.go:72` `isStoreFailure` uses `errors.As(…, net.Error)` on model-row reads.
      Even if an engine error reached it, the kept inner `*net.OpError` and `context.DeadlineExceeded` still satisfy
      `net.Error` and `errors.Is`.
    - No caller type-asserts `*url.Error` on an engine error. The implementer re-runs this grep first.
- **No per-site redaction** for S2, S5-S17 and S19. Their producers are upstream (D6 adopts upstream) or carry
  fixed text, identifiers or user input.

| Pin | Cell | Mutant that must turn it red |
|---|---|---|
| P1 | `send` against a closed port: the error text contains neither the host nor the port, and `errors.Is` reaches the dial cause (unit, `httptest` server closed) | remove the R1 mapping |
| P2 | `send` with a non-2xx reply: `StatusError` text keeps the method, path and status, and no host | `StatusError` prints `u.String()` |
| P3 | `NewClient` refuses userinfo and query endpoints. There is no existing pin (lead grep of `internal/engine/qdrant/*_test.go` finds no endpoint-refusal case), so P3 is new | drop the `u.User != nil` check; drop the `RawQuery` check |
| P4 | S3 end-to-end at handler level: a Qdrant transport failure during a status toggle answers `partial failure: …` without the host | remove R1 |

L-section: R1 lands with a line in the L-section that owns the Qdrant connector, plus the U14 "v1.1.0 merge
decisions" D6 note (sinks adopted; C1 mapped at source; X1-X4 recorded as pre-existing).

## 7. (r2) Reach of a source-side C1 fix (input to the D6 re-review; lead, wp17 `a6ad1c9b9`)

The carrier is server-supplied reply text, not the transport error. The smallest change keeps the `StatusError` type
and fields, and changes only what text leaves the client.

| Item | Fact | Evidence |
|---|---|---|
| Server-text prints in `engine/qdrant` (non-test) | Three: `StatusError.Error()` prints `Body` (`connector.go:48`); `Qdrant status %q` (`:131`); `did not complete: %s` of `envelope.Result` (`:151`). There are no others. | `grep "envelope.Result\|envelope.Status\|e.Body"` over `internal/engine/qdrant/*.go` |
| Consumers of `StatusError` | Seven, all in-package, all branch on `.Status` (404 or 409) only; none reads `Body`: `chunkstore.go:91`, `:164`, `:229`, `:443`; `docengine.go:543`; `vision.go:244`, `:339`. None outside `engine/qdrant`. | grep `StatusError` over `internal`, `cmd` |
| Callers matching on Qdrant error text | None found. (`strings.Contains(err.Error(), …)` sites in `engine/` belong to other engines: elasticsearch, nats.) | grep |
| Tests asserting Qdrant error text | None (no `HTTP %d` / `did not complete` / `Qdrant status` assertions on Qdrant errors) | grep `*_test.go` |
| Persisted copies | Engine errors are persisted in ingestion progress messages (e.g. `forkrun/enrichment_marker.go:195` `attempt failed: %v`). There the body is a diagnostic, so the full detail must go to the server log at the client before the text is dropped. | grep |
| Transport side (host:port) | `*url.Error` / `*net.OpError` carry the Qdrant address. Upstream DB and kvrocks dial errors put an address into the same bodies through the S14 wraps under D6 (INFERRED from the drivers' `net.OpError`; not fault-injected). So host:port is a class D6 already accepts, and a separate, optional row for the re-review. | sol F2; S14 |

## 8. Open items for the D6 re-review (r2, replaces the r1 reviewer questions)

1. Ruling: C1 reply text (fs paths possible) is the hit. Is a lab-side source fix in `engine/qdrant/connector.go`
   (keep `StatusError` fields; `Error()` and the two envelope errors stop printing server text; the full detail is
   logged at the client) within "adopt upstream"? If so it is a PLAN amendment with one sol pass. Otherwise the
   operator rules.
2. Host:port (transport side): leave it, as the same class as upstream's DB dial errors, or map it as well?
3. C2 (DB driver text through lab permission and fork-guard code, S1, S14, S21): no redaction, the same class
   upstream exposes under D6. Confirm.
4. X1-X4: register handling (see the register note in `review_enum_dispositions_r1.md`).
