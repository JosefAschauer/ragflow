# U10 D6 re-review amendment, review round 2 of 2 (2026-12-09)

- Reviewer: codex gpt-6.2-sol (profile: default), via the codex-code-reviewer agent (Claude Opus). Each finding's STATUS line says which parts the agent re-read and which rest on Codex alone. Where the agent's verdict differs from Codex's, both are given.
- Binary: `~/.codex/packages/app-server-daemon/releases/0.175.0-x86_64-unknown-linux-musl/bin/codex` (OpenAI Codex v0.175.0), `-s read-only`, `--skip-git-repo-check`, `-C /home/jo/rf/ragflow_go-wp17`, stdin from /dev/null, `timeout 2700`.
- Exit status: 0. The final report is present, 141,254 tokens. The three `ERROR:` lines in the log come from a skill file Codex read (`graphify`). They are not run failures.
- Trees: the docs tree is unchanged (`M AGENTS.md` was already there before the run). In the wp17 tree `cmd/ragflow_server_port_test.go` turned up modified (+18). Its mtime is 19:10:10Z, after Codex had finished (log mtime 19:09:47Z), and Codex ran read-only. So the edit came from another agent, likely U11, and not from this review. The lead should confirm that. `.serena/project.yml` mtime (wp17 2026-12-08, docs 2026-10-29) predates the run.
- Scope: `inputs/u10/d6_rereview_amendment.md` §1-§8, and the PLAN edits in `92a2cdcea` (§1 D6, §7 U10, the §8 note and the operator item). Code at wp17 `a6ad1c9b9`.

## Impact checked

| Symbol | Tool | Result |
|---|---|---|
| `Client.send` | `codegraph callers send --file internal/engine/qdrant/connector.go` (agent) | 4 production callers: `request` (connector.go:80), `ChunkStore.targets` (chunkstore_search.go:211), `ListCollections` (vision.go:49), `DocEngine.Ping` (docengine.go:71). Test fixture `u7itStore`. Codex `impact send`: 56 affected symbols |
| `Client.request` | `codegraph callers request --file …` (agent) | 43 call sites, all inside `internal/engine/qdrant` (chunkstore*, docengine, storage, vision*, visual_graph, connector) |
| `StatusError` / `Body` | literal grep (agent and Codex). **Serena was not run (gap).** | 7 production readers branch on `.Status` only: chunkstore.go:91,164(409),229,443; docengine.go:543; vision.go:244,339. `Body` has one reader, `StatusError.Error()`. Tests: getchunk_missing_test.go:72 asserts the exact old text `HTTP 500: boom`. getchunk_missing_test.go:75,89 and vision_quantization_test.go:204 check `.Status` |
| `.Do(` bypass | grep (agent) | none. connector.go:104 is the only HTTP call in the package |
| Post-`send` reply values in errors | grep `fmt.Errorf` in non-test package files (agent) | docengine.go:435 (and storage.go:160/301, visual_graph.go:124, chunkstore_update.go:307): `duplicate … point %s` of the reply point ID. chunkstore_update.go:263: `status %q` of the batch reply status. connector.go:320: `%+v` of the reply schema. See F1 |
| Error-chain consumers | Codex grep plus agent read | `forkrun/enrich_failure.go:72` `errors.As(net.Error)` survives through `Unwrap`. `document_dataset_update.go:146` matches `"3022"` on error text (F5) |
| `internal/common` imports | `go list -deps ./common` (agent) | only `ragflow/internal/pyvalue` → no cycle |

## Findings

### F1
- UNIT: §2/§4 "one lab site" claim; C1 closure (RC-611)
- VERDICT: CHANGE (Codex rated it BLOCKER; downgraded, see REASON)
- REASON: After a successful `send`, the package still puts values decoded from the reply into error text: the reply point ID (docengine.go:435 `duplicate scroll point %s`, reached on S3 according to Codex), the batch op status (chunkstore_update.go:263 `status %q`), and the schema (connector.go:320). The downgrade rests on one premise: Qdrant's API types bound these values (point IDs are UUID or unsigned int; op `status` is an enum). So stock Qdrant cannot put a path in them. **Nobody checked that typing in this session.** If the lead does not accept the premise, F1 is a BLOCKER, as Codex rated it, and the verdict is REVISE. But §3 treats the same kind of bounded field as server text: it redacts the envelope `status` at `:131`, and Q7 pins a sentinel `status`. §4's "one lab site" is therefore not literally true. The plan must either name the rule ("values Qdrant's schema types bound are allowed") and list these sites, or redact them too.
- EVIDENCE: docengine.go:431-435; storage.go:113-118; chunkstore_update.go:254-265; connector.go:319-320; Codex chain wiki_refresh.go:67 → document_dataset_update.go:141 → handler/document.go:573.
- SCOPE: amendment §3/§4 text (one added row group plus the rule). Optionally fixed text at chunkstore_update.go:263 (lab file).
- STATUS: the agent re-read the four interpolation sites and the scroll decode. The S3 call chain (wiki_refresh → document_dataset_update → handler) rests on Codex alone. Whether the chunkstore_update.go:263 reply value reaches a body sink is unchecked. It is the same kind of value that Q7's second cell treats as server text. Qdrant typing premise: not checked.

### F2
- UNIT: §5 C2 / PLAN §8 operator item ("lab-only redaction closes nothing")
- VERDICT: NOTE. Codex rated it BLOCKER, and the agent rejects that after reading the sinks; see REASON.
- REASON: Codex says S14 and S21 carry lab DB-text producers (S14: lab M3 `policy.go:540-543`; S21: lab `refuseForkChunkWrite` → `fork guard: <GORM err>`), and that redacting them would close those exposures. The agent ran the sole-producer test for each sink, asking whether an upstream DB-text producer reaches the same sink in the merged tree:
  - S14 `ListDatasets`: yes. The same `database operation failed: %w` (crud.go:1122) also wraps `kbDAO.ListByQuery` (crud.go:1085-1088) and the upstream checker errors.
  - S21 `PrecheckAddChunk` → `respondCodedError`: yes. `checkChunkEditableDSL` → `LoadPipelineDSL` → `loadCanvasDSLJSON` returns `load canvas %s: %w` of the `UserCanvasDAO.GetByID` error (pipeline_params.go:44-49). That reaches the same body as `chunk add requires a pipeline with a reachable Tokenizer: <err>` (chunk.go:1985-1986). The line is present at `v1.1.0` (tag chunk.go:1867-1868).
  - S3: yes. `Database error (Document update): <err>` (document_dataset_update.go:126).
  - S1: not tested.

  So on S14, S21 and S3, redacting the lab producer leaves the sink printing the same MySQL class from upstream code. The §5 reasoning holds for them, and the operator item is the right route. Wording: §5 should cite the upstream producer per sink (above) instead of "S14's wraps print GORM errors from DAO bodies", which r2's own F4 exception contradicts for the lab producer. The S1 router `fork profile classification: <GORM>` sink was not tested here. If no upstream DB producer reaches S1, that lab site falls under D6's "one by one" rule. The implementer checks S1 in the U10 impact step.
- EVIDENCE: crud.go:1085-1122; chunk.go:1940-1953, :1985-1986; postprocess.go:171-189; pipeline_params.go:40-56; `git show v1.1.0:internal/service/chunk/chunk.go` :1867-1868; document_dataset_update.go:126; permission/response/errors.go:49-68.
- SCOPE: amendment §5 and PLAN §8 operator-item wording; an S1 sole-producer check in the U10 impact step.
- STATUS: the agent re-read every cited line. The S1 row is not tested.

### F3
- UNIT: §2.1 log level split; Q8
- VERDICT: CHANGE
- REASON: 404/409 are expected only at the seven consumers. The client logs by status, so a 404 that propagates as a failure is logged at Debug only, and its body diagnostic is lost at the default level. Example: a write to a missing collection (`TestA404OutsideGetChunkStaysAnError`). That contradicts the stated reason for the log, "without this log the diagnostic is lost". Separately, `zap.Error(Err)` is not bounded by `logBodyBytes`. A JSON number error quotes the whole literal (encoding/json decode.go ~1006), so one log line can grow toward the 64 MiB response cap.
- EVIDENCE: amendment :40-46; getchunk_missing_test.go:81-93; chunkstore.go:164 (only 409 reader); go1.27.4 encoding/json/decode.go:1006 (Codex).
- SCOPE: the §2.1 log contract. Options: log every `StatusError` at Debug in the client and let the persisting caller decide, or let the consumers re-log. Also bound the cause field with the same constant. Q8 gains a 409 cell and an over-cap body cell.
- STATUS: the agent re-read the consumers and the test. The json decode.go line rests on Codex.

### F4
- UNIT: §2.1 vs §3 contract consistency; returned `Path`
- VERDICT: CHANGE
- REASON: (a) §2.1 says every non-nil `send` error is one of the two lab types. §3 keeps `:93`, `:99`, `:111` and `:118` as plain errors, and two of them come after the request is built. The text must say which holds. (b) "`StatusError` for any non-2xx" must not be read as moving the status check ahead of the body read or the size check (connector.go:113-121). If it were, a cut or oversized 404 would become a "handled missing" result. (c) `Path` is `u.Path`, which includes the configured endpoint's base path (lab config, connector.go:87). The error should carry the operation `target` path, not the configured prefix. (d) NOTE: `:99` "no" holds only because the URL cannot fail to parse. If it did, the `*url.Error` would carry host:port.
- EVIDENCE: connector.go:84-121; amendment :25-26, :54-67.
- SCOPE: amendment §2.1/§3 wording; `Path` source in the new types.
- STATUS: the agent re-read connector.go:84-151.

### F5
- UNIT: §6/§7 impact. Existing text consumers not named in the plan
- VERDICT: CHANGE
- REASON: getchunk_missing_test.go:72 asserts `qdrant POST /collections/ragflow_t1/points: HTTP 500: boom` and goes red under U10. The plan should name it and rewrite it (keeping its `errors.As` status check) so the implementer does not count it as a surviving mutant or a fail state. `document_dataset_update.go:146` matches `"3022"` (an Infinity code) on errors that also come from the Qdrant route. That is not a match on Qdrant text, but the plan should record it so it does not trigger fail state (a).
- EVIDENCE: getchunk_missing_test.go:63-78; document_dataset_update.go:141-146 (the match is at :146).
- SCOPE: amendment §6/§7 text; the one existing test.
- STATUS: the agent re-read both.

### F6
- UNIT: §6 pins Q1-Q9
- VERDICT: CHANGE
- REASON: (a) Q7's first cell: if `status` is literally `"error"` and the sentinel is elsewhere, the mutant "restore `%q`" prints only `"error"` and survives. The sentinel must be the `status` string itself. (b) The `:128` (syntax/type), `:136` (decode into `out`) and `:143` (false result) cells have no pin. (c) Q8 has no 409 cell and no over-cap body cell (F3). (d) Q1's `errors.As(&net.Error)` holds for the raw `*url.Error` itself, so it proves nothing about cause preservation. Assert `*net.OpError` beneath it. (e) The offline methods are feasible: loopback `httptest` works under `--network none`, as the existing package tests show; a `DialContext` can return `*net.DNSError`; `CheckRedirect` refuses before any dial. In Q3 the handler must be released in cleanup, or `httptest.Server.Close` blocks. `timeoutError.Is(context.DeadlineExceeded)` holds (transport.go:2956). (f) Q9 is already held by the existing 404 tests (getchunk_missing_test.go, vision_quantization_test.go:204).
- EVIDENCE: amendment :111-124; connector.go:127-151; net/url/url.go:39-46; net/http/transport.go:2949-2956.
- SCOPE: amendment §6 table only.
- STATUS: the agent re-read the stdlib lines and the pin table. Mutants were not run (plan review).

### F7
- UNIT: §7 step 3 verification
- VERDICT: NOTE
- REASON: The plan runs `build.sh --test` and then the binary's help, with no explicit server build in between, so the help check could run a stale binary.
- EVIDENCE: amendment :135-136.
- SCOPE: §7 step 3 wording (add `bash build.sh --go` before the help checks).
- STATUS: Codex finding. The agent read the amendment line, not build.sh.

## Answers (§8 order)
1. Yes. `connector.go` is absent at `v1.1.0` (`git cat-file -e` → "exists on disk, but not in 'v1.1.0'"), and the fix touches no upstream line, so no operator ruling is needed for the connector change.
2. The table lists every explicit return of `send`, and the `request` return is noted below it. After the change no `send` row prints a host, port, address, Location or reply text, apart from the configured base path (F4c). Text still leaks outside `send`, through post-decode sites in the package (F1). These are bounded by Qdrant's types.
3. Accept the operator item. Upstream DB-text producers reach S14, S21 and S3 (F2), so a lab-only redaction there closes nothing. S1 is not tested; the implementer checks it in the U10 impact step. §5's wording needs the per-sink evidence.
4. Nil-safety holds (logger.go:305-316). No cycle (`common` → `pyvalue` only). The level split and the bound need F3.
5. Mostly feasible. Gaps are in F6.
6. Yes. The agent re-read the r2 header line and the S1, S3, S4, S14, S20 and S21 rows: C1 is marked on S1/S3/S4, the router producer on S1/S3, `purge.go` on S3, the S14 exception, S20, and S21. §2 and the §6 "R1 withdrawn" rest on Codex alone. Amendment §5 still reasons as if the F4 exception were absent (F2 wording).

## Verdict

- Agent: **APPROVE WITH CHANGES**.
- Codex: **REVISE**, with two BLOCKERs:
  - F1 (the post-decode reply ID). Downgraded to CHANGE, but only on the unchecked Qdrant-typing premise.
  - F2 (C2 lab producers). Rejected after the sole-producer reads: upstream DB text reaches S14, S21 and S3.

The connector source fix is within D6. Before U10 code, the amendment needs F3 (log level and cause bound) and F6 (pin gaps). F1 and F4 need §3/§4 text: the bounded-value rule or redaction, and the contract wording plus `Path`. F5 needs the existing assertion named. F2 needs §5 wording plus the S1 check. F7 is a step wording fix. None needs a third review round if applied as stated. If the lead rejects F1's typing premise, the verdict is REVISE.

Remaining risk:
- F1's reply values bounded by Qdrant's schema: **pre-existing** lab code that 085 made reachable in bodies.
- S1's router GORM text: **not tested** for a shared upstream producer. If the lab router is the only producer, it is a merge regression.
- C2 on S14, S21 and S3: **adopted upstream** behaviour (operator item).
- X4: **pre-existing** (RC-612).
- The Warn-level body in persisted log files: a **new, intended** exposure, outside D6's body scope.
