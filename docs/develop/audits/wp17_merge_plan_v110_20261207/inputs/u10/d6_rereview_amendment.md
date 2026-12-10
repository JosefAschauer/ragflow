# D6 re-review: PLAN amendment (2026-12-09, lead; enum review round 2 of 2)

Tree: `wp17/merge-v110` at `a6ad1c9b9`, worktree `/home/jo/rf/ragflow_go-wp17`. Inputs: `enum_u10.md` r2 (§1 sinks,
§2 classes, §7 reach, §8 open items), `review_enum_dispositions_r1.md`, sol r1 `../../review_u10enum_sol_r1.md`.
This file carries the detail. PLAN §1 D6, §7 U10 and the §8 note "D6 re-review" point here.

## 1. What triggered the re-review

Sol r1 F1 (accepted): C1, the lab Qdrant client's reply text, can carry Qdrant-container filesystem paths to S1, S3
and S4, plus the already-open X1-X3. That text is third-party, and its content cannot be bounded per sink. This is the
PLAN §7 U10 fail state.

## 2. Ruling proposed: the D6 adopt ruling stands; U10 changes from per-sink redaction to a source fix at the lab client

- **What it applies.** D6's own test is "credentials, DSNs, paths in lab-written values". C1 fails it on paths, and
  its producer is one lab-only file, `internal/engine/qdrant/connector.go`. The file does not exist at the tag.
- **Upstream lines.** None are touched: no handler sink that `085dc5e88` owns, and no upstream wrap. The adopt ruling
  is unchanged, so this stays a PLAN amendment and is not an operator item.
- **Superseded shape.** The handover's "keep `StatusError`, change three prints" is superseded. A grep for three
  identifiers cannot see server text that arrives inside stdlib errors. The redirect row in §3 is such a case: it is
  server-supplied and goes through `*url.Error`.

### 2.1 Shape (one shape; supersedes enum §7 "smallest change" and the dispositions file's wrapper sketch)

(r3, sol r2 F4) Every `send` error that can carry server or transport text is one of two lab types. Neither prints
server text, host or port. Four returns stay plain, and §3 lists them: `:93` and `:99` happen before anything is
sent, and `:111` and `:118` are lab constants. **The order in `send` is unchanged.** The status check still comes
after the body read and the size check (`:113-121`), so a cut or oversized 404 stays a read or size failure and never
becomes a handled "missing".
**`Path` in both types is the operation `target` path**: the part before `?`, without the configured endpoint's
base prefix (`:87`).
- **`*StatusError`, any non-2xx reply.** It keeps `Method`, `Path` and `Status`. **`Body` is deleted.** No reader
  exists: the seven consumers branch on `.Status` only (enum §7), and no test builds the type with `Body` (lead grep,
  `StatusError{` over `internal`). `Error()` prints `qdrant <Method> <Path>: HTTP <Status>`.
- **`*RequestError{Method, Path, Class, Err}`, every other failure after the request is built.**
  - `Error()` prints `qdrant <Method> <Path>: <Class>`.
  - `Unwrap()` returns `Err`, so `errors.Is` (context errors) and `errors.As(…, net.Error)` keep working. The latter
    is used by `forkrun/enrich_failure.go:72` (enum §6, still valid as a reach fact).
  - `Class` is a fixed lab string: `transport`, `timeout`, `response read`, `invalid response`,
    `status <envelope status>` or `operation not completed`.
  - The `status` class does **not** print the envelope value; it prints `not ok`. The value is server text.
- **The client log.** It runs once per failure, in `send`, through `common.Warn` / `common.Debug` with zap fields:
  method, path, status (if any), class, the cause (`zap.Error(Err)`), and for non-2xx or envelope failures the body
  prefix.
  - **Level:** Debug for a `StatusError` with 404 or 409, the two statuses the seven consumers handle as expected
    outcomes (enum §7). Warn for everything else. So no expected path logs at Warn.
    - (r3, sol r2 F3) A 404 that a caller propagates as a failure (`TestA404OutsideGetChunkStaysAnError`) still
      carries method, operation path and `HTTP 404` in its error text. That text names the missing collection or
      point, and it is persisted. Only the body moves to Debug. Qdrant's 404/409 bodies name the missing or
      conflicting object, which the path already gives. This trade-off is accepted and recorded; consumers do not
      re-log.
  - **Body and cause in the log:** both are bounded by one named constant (`logBodyBytes`, 4096). The cause is
    logged as a truncated string, not `zap.Error`, because a JSON number error quotes the whole literal (sol r2 F3).
    The bound applies to a log line, not to data or a result: `MaxResponseBytes` allows 64 MiB, which is not a log
    line.
  - **Logger in unit tests:** `common.Warn` and `common.Debug` return when `common.Logger == nil`
    (`internal/common/logger.go:305-309`, `:312-316`), so a test with no logger is safe. The log pin installs a zap observer
    core and restores the global logger.
  - **Why log at the client:** ingestion progress messages persist engine errors (enum §7,
    `forkrun/enrichment_marker.go:195`). Without this log the diagnostic is lost.
  - `internal/common` does not import `internal/engine` (lead grep), so the new import makes no cycle. The build
    confirms it.

## 3. Every return in `send` (wp17 `a6ad1c9b9`)

| Line | Today | Server- or address-bearing text today | After |
|---|---|---|---|
| `:93` | `json.Marshal(body)` error | no: lab request body | unchanged (built before the request) |
| `:99` | `NewRequestWithContext` error | no: lab base URL, already validated in `NewClient` (`:62`) | unchanged |
| `:106` | `c.http.Do` error raw: `*url.Error` | **yes**: (a) the full request URL `scheme://host:port/<base>/collections/<name>/…?<query>`; (b) dial/DNS `*net.OpError` / `*net.DNSError` with address and host; (c) **a refused redirect: `url.Error.URL` is set to the server's `Location` header** (go1.27.4 `net/http/client.go:736-738`, lead-read; `CheckRedirect` refuses at `connector.go:73`) | `RequestError{Class: timeout if url.Error.Timeout() else transport, Err: <the *url.Error>}` |
| `:111` | `invalid response byte limit` | no | unchanged |
| `:115` | `io.ReadAll` error raw (not a `*url.Error`) | **yes**: a `*net.OpError` read error prints local and remote addresses | `RequestError{Class: response read}` |
| `:118` | `Qdrant response exceeds %d bytes` | no: lab constant | unchanged |
| `:121` | `StatusError` with `Body` | **yes**: the Qdrant body (C1, paths possible) | `StatusError` without `Body`; body prefix logged |
| `:128` | `invalid Qdrant response: %w` of `json.Unmarshal` | small: a `SyntaxError` echoes one byte of the reply (`invalid character 'x' …`); a type error names lab struct fields | `RequestError{Class: invalid response}` |
| `:131` | `Qdrant status %q` | **yes**: the envelope `status` value | `RequestError{Class: status not ok}` |
| `:136` | `decoder.Decode(out)` error raw | small: a type error names the lab `out` type and a JSON value kind; a syntax error echoes a byte | `RequestError{Class: invalid response}` |
| `:143` | `Qdrant returned false result` | no | `RequestError{Class: operation not completed}` (one class for both "not completed" returns) |
| `:151` | `did not complete: %s` of `envelope.Result` | **yes**: the result JSON | `RequestError{Class: operation not completed}` |

`:99` is "no" only because the validated base URL always parses. If it ever failed, the `*url.Error` would carry
host and port (sol r2 F4d). That is recorded, and `:99` is left unchanged.

**(r3, sol r2 F1) Reply-decoded values after a successful `send`.** A sweep of every formatted `Errorf` in
`internal/engine/qdrant` (non-test) found these values decoded from replies:
- point IDs in "duplicate … point %s" (`docengine.go:435`, `chunkstore_update.go:307`, `connector.go:442`,
  `storage.go:160`, `:301`, `visual_graph.go:124`);
- `docengine.go:709` duplicate metadata id;
- `visual_graph.go:61` `row.ID`;
- vector names (`chunkstore.go:144`, `:174`, `chunkstore_update.go:204`);
- the vision schema `%+v` (`connector.go:320`);
- the batch op `status %q` (`chunkstore_update.go:263`).

**Rule:** a value the lab itself wrote, or mapped onto a lab enum, is in the enum's "identifiers" class and may
stay:
- point IDs are written only through `StorageID` (UUID or non-negative integer, `connector.go:157` ff.);
- metadata ids and `row.ID` are lab-written payload or IDs;
- vector names are created by the lab;
- the schema's quantization is mapped by `quantMode` (`vision.go:130-137`), and the sizes are integers.

A raw Qdrant string the lab did not write is server text. **`chunkstore_update.go:263` is the only one, and it gets
the §2.1 treatment:** the text becomes `Qdrant payload batch on <name>: not completed`, and the status value is
logged. So the source fix spans one lab package, `internal/engine/qdrant`, at `send` plus `:263`.

`request` (`:77-81`) returns `invalid collection name %q` before `send`. That text is a collection identifier (enum
class "identifiers"), and it stays.

**Host:port (enum §8 item 2) is settled by the shape, not by an argument.** Row `:106` carries server text through the
redirect path. So the whole transport error leaves the body, and host and port go with it. The INFERRED "upstream DB
dial errors expose the same" is no longer needed for C1.

## 4. Routes for Qdrant reply text other than this client (advisor item 5)

| Route | Reaches a body sink? | Covered by the source fix? |
|---|---|---|
| `engine/qdrant` `Client`: the API engine (`backends_default.go:75`) and forkrun enrichment (`forkrun/enrich.go:297`) | yes: S1, S3, S4, X1-X3 | **yes** |
| `forkquery.Gateway` (`forkquery/gateway.go:301-317`): relays raw Qdrant replies to the Python worker, which can raise and is printed as `repr(error)` on fork `/retrieval` and the dify fork path | yes, through X4, which was already open before 085 | no. This is X4 / RC-612 (class C, pre-existing, prod-mirrored), not a D6 consequence |
| `forkindex` gateway (`ingestion/forkindex/gateway.go:1072-1084`): the ingestion-side relay | no body sink: worker results go to progress messages (X5) | n/a |
| `forkquery/labdata.Qdrant` prints `%.300s` of the body (`labdata/qdrant.go:82`) | no: no non-test importer of `forkquery/labdata` in the module (lead grep) | n/a |
| sidecar `ProcessError` | no: prints a regex-bounded code only (enum §2, `caller.go:133`) | n/a |

So one lab package (`send` plus `chunkstore_update.go:263`, §3 r3) covers every Qdrant-text route that D6 opened.
The only other carrier is X4, which is pre-existing and registered.

## 5. C2 against D6's test (enum §8 item 3)

**Fact.** The MySQL driver prints the server's message verbatim (go-sql-driver v1.7.0 `errors.go:64-70`,
`packets.go:600-601`). Some MySQL server error templates name a file (ER_CANT_CREATE_FILE "Can't create file '%s'",
ER_ERROR_ON_READ "Error reading file '%s'"). That comes from the MySQL error reference, not from a fault injection.
So by D6's test **C2 can carry a server path**, just as C1 can.

**But it is not a lab class.** The producer is the DB driver.
- **Lab sites:** 11 wraps: `permission/policy.go:652`, `dao/fork_profile.go:580`, `forkprofile/forkprofile.go:89`,
  and eight `fork profile of dataset %s: %w` wraps.
- **Sinks C2 reaches (r3, sol r2 F2, read by the reviewing agent).** Upstream DB text reaches each of them, so a lab-only
  redaction would not close the sink:
  - **S14** `ListDatasets`: `kbDAO.ListByQuery` under the same wrap (`service/dataset/crud.go:1122`). This is the
    F4 exception's own sink. The wrap prints the lab permission error *and* upstream DAO text.
  - **S21:** `checkChunkEditableDSL` → `loadCanvasDSLJSON` "load canvas %s: %w" of `UserCanvasDAO.GetByID`
    (`handler/chunk.go:1985-1986`, present at `v1.1.0`).
  - **S3:** `document_dataset_update.go:126`.
  - **S1: not checked.** The router's GORM text may be its only DB-text producer. If so, a C2 redaction there would
    close S1. **The implementer checks this in the impact step (§7).** If the lab router is S1's only DB-text producer,
    the result goes to the operator item below with that fact. It is not redacted in U10.
- **Driver or GORM layer:** a fix there touches upstream code, which changes the adopt ruling.

**Proposed.** No lab redaction for C2. Record it as an **operator item**: "D6 adopts upstream sinks that print MySQL
server text, which can name server file paths. Raise it upstream, or redact at a shared layer later?" It does not
block U10 or the deploy. If sol or the operator rules otherwise, C2 becomes its own unit, and U10 is unaffected.

## 6. U10 pins (implementer; each with the mutant that must turn it red)

All are unit tier, in `internal/engine/qdrant`, with no network. The test runner is `--network none`, so DNS and dial
failures are injected through the `http.Client` transport, not resolved.

| Pin | Cell | Assert | Mutant |
|---|---|---|---|
| Q1 | closed port (`httptest` server closed) | text is `qdrant <M> <path>: transport`, with no host and no port; `errors.As(err, &*net.OpError)` holds (the cause under the `*url.Error`; r3, F6d) | return the `Do` error raw; `Unwrap` returns nil |
| Q2 | DNS failure (transport `DialContext` returns a `*net.DNSError` for a sentinel host name) | no sentinel host in the text; `errors.As(*net.DNSError)` holds | `Error()` appends `Err` |
| Q3 | timeout (client timeout below a handler that blocks on a channel; the channel is closed in `t.Cleanup` before `Server.Close`, r3 F6e) | class `timeout`; `errors.Is(err, context.DeadlineExceeded)` | class always `transport` |
| Q4 | refused redirect (`302` with `Location: http://sentinel-loc/…`) | no `sentinel-loc` in the text | return the `Do` error raw |
| Q5 | body-read cut (a transport whose body `Read` returns a `*net.OpError` with sentinel addresses) | class `response read`, no sentinel address | return the `ReadAll` error raw |
| Q6 | 500 whose body holds a path (`/qdrant/storage/sentinel/wal`) | text `qdrant <M> <path>: HTTP 500`, no sentinel; `errors.As(*StatusError)` with `Status==500`; `Path` has no base prefix (endpoint with a sentinel base path) | re-add the body to `Error()` (re-add the field); `Path = u.Path` |
| Q7 | 2xx envelope whose `status` **is** the sentinel string (r3, F6a); 2xx with result `{"status":"sentinel-acknowledged"}` | no sentinel in either text | restore `%q` of `envelope.Status`; restore `%s` of `envelope.Result` |
| Q7b | (r3, F6b) `:128` a non-JSON 2xx body whose first byte is a sentinel character; `:136` a result whose type mismatches `out`; `:143` result `false` | class `invalid response` / `invalid response` / `operation not completed`; no reply bytes in the text | return the json error raw (`%w` in text); return `Decode` error raw; old fixed text (pin asserts the class) |
| Q7c | (r3, F1) `chunkstore_update.go:263` batch op with status the sentinel string | text `… not completed`, no sentinel; status in the log | restore `status %q` |
| Q8 | log (zap observer): Q6 at Warn with the sentinel path in the body field; a 404 and a 409 at Debug, not Warn; an over-cap body and an over-cap cause truncated to `logBodyBytes` (r3, F3/F6c) | as stated | log 404 or 409 at Warn; drop the body field; drop the truncation |
| Q9 | consumer: a 404 branch still treats a 404 as handled | held by existing tests (`getchunk_missing_test.go`, `vision_quantization_test.go:204`; r3, F6f) | `StatusError` replaced by `RequestError` for non-2xx, run against those tests |

**Existing assertion that changes (r3, F5):** `getchunk_missing_test.go:72` asserts the old text
`qdrant POST /collections/ragflow_t1/points: HTTP 500: boom`. U10 rewrites it to the new text, keeps its
`errors.As` status check, and adds that `boom` is absent. This is an expected edit. It is neither fail state (a) nor a
surviving mutant.

## 7. Implementer's first step and records

1. Impact: `codegraph callers send` / `request`, Serena `find_referencing_symbols` on `StatusError` and on `Body`.
   Re-run the enum §6 grep for `*url.Error` or `net.Error` callers on engine errors. If anything reads `Body` or
   matches Qdrant text, stop and report.
   - Known and not a stop: `document_dataset_update.go:146` matches `"3022"`, an Infinity code, on errors that can
     come from the Qdrant route. That is not Qdrant text (r3, F5).
   - The S1 C2 check (§5): trace S1's DB-text producers and report whether the lab router is the only one.
2. L-section: **L17** (Qdrant DocEngine, `go_lab_rebase_prompt.md:834`) gains a line in the same commit: "the Qdrant
   client returns no server text, host or address; the detail is logged at the client (D6, U10)". The U14
   "v1.1.0 merge decisions" D6 note: sinks adopted; C1 closed at source; C2 an operator item; X1-X4 registered
   (RC-611 closes with U10; RC-612, RC-613 stay).
3. Verify, through the wp17 runner (`inputs/u3/wp17run.sh`):
   - `test` on `./internal/engine/qdrant/...`;
   - the full unit tier;
   - `build --go` (r3, F7);
   - then the built binary's help for `--api` and `--ingestor` (the engine is shared), with `ld.lld` checked.

## 8. Questions for sol (round 2 of 2, the last; answered in `../../review_u10d6_sol_r2.md`, dispositions in §9)

1. Is §2 within the D6 adopt ruling (lab-only file, no upstream line), so that it needs no operator ruling?
2. Is the §3 table complete for `send`? Does any row leak server or address text after the change?
3. C2 (§5): accept "no lab redaction + operator item", or require something now?
4. Log design (§2.1): the level split, the body bound, the logger-nil safety.
5. Do the pins Q1-Q9 cover the cells, and does each mutant bite?
6. Were the r1 dispositions F1-F6 applied in enum r2 (§1 S1, S3, S4, S14, S20, S21; §2; §6 withdrawn)?

## 9. r3: sol r2 dispositions (lead, 2026-12-09; the review cap is reached, so no round 3)

Review: `../../review_u10d6_sol_r2.md`. Codex said REVISE (F1, F2 BLOCKER). The reviewing agent said APPROVE WITH
CHANGES: F1 downgraded, F2 rejected after reading the sole producers. `.serena/project.yml` is unchanged in both
trees.

| # | Disposition |
|---|---|
| F1 | **Accepted in part.** The lead re-read the three cited sites and swept every formatted `Errorf` in the package (§3 r3). The typing premise is not needed. The rule is "lab-written or lab-mapped values are identifiers", and each site is checked against it. `chunkstore_update.go:263` is the one raw Qdrant string, and it is redacted (pin Q7c). The others stay. §4 now says "one lab package". |
| F2 | **Accepted as wording plus a check.** §5 cites the upstream DB-text producers per sink (S14, S21, S3). S1 is checked in the impact step. C2 stays an operator item. |
| F3 | **Accepted in part.** The cause is bounded together with the body (truncated string). Q8 gains a 409 cell and over-cap cells. The level split stays, and the trade-off is recorded in §2.1: a propagated 404 keeps method, path and status in its persisted text. |
| F4 | **Accepted.** §2.1 states which returns stay plain, that the order is unchanged, and that `Path` is the operation path. `:99` is recorded in §3. |
| F5 | **Accepted.** The changing assertion is named in §6. The `3022` match is recorded in §7. |
| F6 | **Accepted.** Q1, Q3 and Q7 are fixed. Q7b and Q7c are added. Q9 points at the existing tests. |
| F7 | **Accepted.** §7 step 3 builds before the help checks. |

**Remaining risk (round 2 close):**
- F1's identifier values: pre-existing lab code that `085dc5e88` made reachable; accepted under the rule.
- S1's C2 exposure: pending the impact-step check. It would be a D6 consequence, and it goes to the operator item.
- C2 on S3, S14 and S21: adopted upstream behaviour.
- X4: pre-existing (RC-612).
- The body at Warn level in log files: new and intended, outside D6's body scope.

None blocks U10 code.

## 10. U10 diff r1: dispositions (lead, 2026-12-09; diff review round 1 of 2)

Review: `../../review_u10diff_sol_r1.md` on `2a4def0a6`. Codex said REVISE; the reviewing agent said APPROVE WITH
CHANGES.

**F1 is fail state (a), found in review instead of in the impact step.** The impact sweeps were keyed on the client's
own format strings and on call forms, not on the transport texts the stdlib puts into the cause.
- **The matcher:** the upstream syncer classifier `isTransientSyncError` (`internal/syncer/transient_error.go:61-85`,
  identical to `v1.1.0`). It uses types first (`service.IsRetryable`, which is `errors.AsType[*RetryableError]` only,
  `service/sync_document_sink.go:83-88`; `io.ErrUnexpectedEOF`; `net.Error` with `Timeout()`/`Temporary()`). After
  that it matches the text.
- **The reach** (reviewer-traced): syncer `DeleteStale` → `DeleteDocument` → `deleteDocEngineData` (`%w`) →
  `DeleteChunks` → `send`. `task_worker.go:196-197` then calls `maxTaskRetries` / `taskErrorClass`.
- **Lead sweep** for `connection refused|connection reset|unexpected eof|dial tcp|no such host|i/o timeout` over non-test
  `internal` and `cmd`: the only other matcher is the CLI skill hub (`cli/filesystem/skill_hub/source/clawhub.go:598-602`),
  which is not a Qdrant path.

**Matrix: classifier literal × `send` return after `2a4def0a6`**

| Literal | Old route | After `2a4def0a6` | Fix |
|---|---|---|---|
| `connection refused` | text of the `Do` error | **lost** (text `transport`; ECONNREFUSED is not `Temporary()`) | errno token |
| `connection reset` | text of the `Do` / `ReadAll` error | **lost** (ECONNRESET is `Temporary()` only for `accept`) | errno token |
| `unexpected eof` | text / `errors.Is` | kept: `errors.Is(io.ErrUnexpectedEOF)` through `Unwrap` | none |
| `timeout` | text / `net.Error` | kept: class `timeout`, and `Timeout()` through `Unwrap` | none |
| `temporary` | DNS text / `net.Error` | kept: `Temporary()` through `Unwrap` | none |
| `http 429`, `http 5xx` | StatusError text | kept: `HTTP <n>` lowercases to `http <n>` | none |
| `timeout`, `temporary`, `too many requests` in a **non-2xx body** | the body was in the text | **lost** for a status outside 429/500/502/503/504 (e.g. 408) | status-text token |

The Qdrant status-to-code mapping was not read at source; no Qdrant source is available locally. (Corrected by diff
r2 F1.) The status-text token restores only the codes whose standard text holds a classifier word: 408 is new, and
429 and 504 were already transient. Any other non-2xx whose body alone said "timeout", "temporary" or "too many
requests" is now `non_transient`, with 3 attempts instead of 4. That includes standard codes such as 400, 403, 409
and 501.

**Shape change (amends §2.1 and §6):**
- **`RequestError` classes `transport` and `response read`** gain a suffix derived from the cause by
  `errors.Is(cause, syscall.ECONNREFUSED)` → `: connection refused` and `errors.Is(cause, syscall.ECONNRESET)` →
  `: connection reset`. The suffix is never taken from the cause's text. `timeout` keeps precedence. The phase stays
  in the class.
- **`StatusError.Error()`** prints `qdrant <M> <P>: HTTP <n> <http.StatusText(n)>`, which is stdlib text derived from
  the code, not server text. A 408 then reads `Request Timeout` and a 429 `Too Many Requests`. When `StatusText` is
  empty, nothing is appended.
- **Pins:** Q1's exact text gains `: connection refused`. New consumer pins go in `internal/syncer`: real client
  errors, wrapped with `%w` as `deleteDocEngineData` does, go into `taskErrorClass` and `maxTaskRetries`, one cell per
  restored row (refused, reset on the read path, 408). These pins are a control on three trees: green with
  `b065f0417`'s client overlaid, red on `2a4def0a6`, green with the fix. Mutants: dropping each token turns its pin
  red. Every pin whose text changed is re-run.

| # | Disposition |
|---|---|
| F1 | **Accepted:** the fix above, in one fix round. |
| F2 | **Accepted as a recorded gap.** The oversize and byte-limit returns log nothing. They are lab constants (design §3, "unchanged"). An oversized reply is a diagnostics gap, not a leak. |
| F3 | **Accepted as is.** It matches the recorded deviation. |
| F4 | **Accepted.** Q1 keeps its closed-port cell, because a real ECONNREFUSED is now needed for the refused token. The theoretical port-reuse race is recorded. |
| F5 | **Accepted.** L17 is reworded: the oversize and byte-limit returns stay plain. L17 also names the new tokens. |

`impl_report.md`'s line "No production text matcher on this client's text" is corrected by this section.

## 11. U10 diff r2: dispositions (lead, 2026-12-09; diff review round 2 of 2, the last)

Review: `../../review_u10diff_sol_r2.md` on `4d14c88db`. The verdict is APPROVE WITH CHANGES, and the code stands.
The record fixes land in one doc commit on `wp17/merge-v110`.

| # | Disposition |
|---|---|
| F1 | **Accepted as a record fix.** §10 is corrected (above), and so is the `impl_report.md` risk line. L17 states the difference from the tag. No code change: mapping body words back would need server text or a per-status table without Qdrant evidence. |
| F2 | **Accepted.** L17 is reworded: the read and size checks come before the status, and all six classes are listed. |
| F3 | **Accepted as recorded.** A 307 without `Location` is now transient, at the cost of one extra retry. L17 states it. |
| F4 | **Recorded gap.** Q10 has no "reset text without errno" cell, so a mutant that took the reset token from the text would survive. It is binding on the next unit that touches `connectionClass`. |

**Remaining risk at close (round cap reached; the operator decides between merging with these gaps and continuing):**
- **F1, regression of U10 against `v1.1.0` / `b065f0417`:** a non-2xx with a body-only transient word, outside
  408/429/5xx-listed, gets 3 syncer attempts instead of 4. The Qdrant codes are unverified.
- **F3, regression of `4d14c88db`, harmless:** a 307 without `Location` is transient.
- **F4, test gap of `4d14c88db`.**
- **Synthetic reset chains:** the stdlib reading supports them. When the client timeout fires during a body read,
  the text reads `response read` with no token, but the error is still a timeout, so it stays transient.
- **Pre-existing and already recorded:** the closed-port race (r1 F4) and the unlogged oversize and byte-limit
  returns (r1 F2).

**Operator decision (2026-12-10): merge with these gaps.** F1 and F3 are accepted; F4 stays binding on the next unit
that touches `connectionClass`. U13a/U13 proceed on `ffdf1d59b`.
