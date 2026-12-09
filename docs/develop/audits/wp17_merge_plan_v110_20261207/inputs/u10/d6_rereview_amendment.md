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

Every non-nil error `send` returns (`connector.go:84-151`) is one of two lab types. Neither prints server text,
host or port. A row in §3 is the only exception.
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
  - **Body in the log:** bounded by a named constant (`logBodyBytes`, 4096). It bounds a log line, not data or a
    result: `MaxResponseBytes` allows 64 MiB, which is not a log line.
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

So "one lab site" holds for every route that D6 opened. The only other carrier is X4, which is pre-existing and
registered.

## 5. C2 against D6's test (enum §8 item 3)

**Fact.** The MySQL driver prints the server's message verbatim (go-sql-driver v1.7.0 `errors.go:64-70`,
`packets.go:600-601`). Some MySQL server error templates name a file (ER_CANT_CREATE_FILE "Can't create file '%s'",
ER_ERROR_ON_READ "Error reading file '%s'"). That comes from the MySQL error reference, not from a fault injection.
So by D6's test **C2 can carry a server path**, just as C1 can.

**But it is not a lab class.** The producer is the DB driver. It reaches bodies through every upstream DAO wrap that
`085dc5e88` opened: S14's wraps print GORM errors from DAO bodies identical to the tag (enum S14, g2 B1-B14). Redacting
the lab wraps alone would close nothing. A DB failure that prints a path reaches upstream routes the same way, and the
lab sites are 11 wraps (`permission/policy.go:652`, `dao/fork_profile.go:580`, `forkprofile/forkprofile.go:89`, and
eight `fork profile of dataset %s: %w` wraps). A fix at the driver or GORM layer touches upstream code, which changes the adopt ruling.

**Proposed.** No lab redaction for C2. Record it as an **operator item**: "D6 adopts upstream sinks that print MySQL
server text, which can name server file paths. Raise it upstream, or redact at a shared layer later?" It does not
block U10 or the deploy. If sol or the operator rules otherwise, C2 becomes its own unit, and U10 is unaffected.

## 6. U10 pins (implementer; each with the mutant that must turn it red)

All are unit tier, in `internal/engine/qdrant`, with no network. The test runner is `--network none`, so DNS and dial
failures are injected through the `http.Client` transport, not resolved.

| Pin | Cell | Assert | Mutant |
|---|---|---|---|
| Q1 | closed port (`httptest` server closed) | text is `qdrant <M> <path>: transport`, with no host and no port; `errors.As(err, &net.Error)` holds | return the `Do` error raw |
| Q2 | DNS failure (transport `DialContext` returns a `*net.DNSError` for a sentinel host name) | no sentinel host in the text; `errors.As(*net.DNSError)` holds | `Error()` appends `Err` |
| Q3 | timeout (client timeout below a handler that blocks) | class `timeout`; `errors.Is(err, context.DeadlineExceeded)` or `net.Error.Timeout()` | class always `transport` |
| Q4 | refused redirect (`302` with `Location: http://sentinel-loc/…`) | no `sentinel-loc` in the text | return the `Do` error raw |
| Q5 | body-read cut (a transport whose body `Read` returns a `*net.OpError` with sentinel addresses) | class `response read`, no sentinel address | return the `ReadAll` error raw |
| Q6 | 500 whose body holds a path (`/qdrant/storage/sentinel/wal`) | text `qdrant <M> <path>: HTTP 500`, no sentinel; `errors.As(*StatusError)` with `Status==500` | re-add the body to `Error()` (re-add the field) |
| Q7 | 2xx envelope `status:"error"` with sentinel text; 2xx with result `{"status":"sentinel-acknowledged"}` | no sentinel in either text | restore `%q` / `%s` of server text |
| Q8 | log: Q6 at Warn, with the sentinel path in the body field; a 404 at Debug, not Warn | zap observer | log 404 at Warn; drop the body field |
| Q9 | consumer: one of the seven 404 branches (e.g. `chunkstore.go:91`) still treats a 404 as handled | existing behaviour | `StatusError` replaced by `RequestError` for non-2xx |

Q9 may already be held by an existing test. If so, the implementer names that test and runs the mutant against it
instead of writing a new pin.

## 7. Implementer's first step and records

1. Impact: `codegraph callers send` / `request`, Serena `find_referencing_symbols` on `StatusError` and on `Body`.
   Re-run the enum §6 grep for `*url.Error` or `net.Error` callers on engine errors. If anything reads `Body` or
   matches Qdrant text, stop and report.
2. L-section: **L17** (Qdrant DocEngine, `go_lab_rebase_prompt.md:834`) gains a line in the same commit: "the Qdrant
   client returns no server text, host or address; the detail is logged at the client (D6, U10)". The U14
   "v1.1.0 merge decisions" D6 note: sinks adopted; C1 closed at source; C2 an operator item; X1-X4 registered
   (RC-611 closes with U10; RC-612, RC-613 stay).
3. Verify: `bash build.sh --test ./internal/engine/qdrant/...`, then the full unit tier, then the binary's help for
   `--api`/`--ingestor` (the engine is shared), with `ld.lld` checked.

## 8. Questions for sol (round 2 of 2, the last)

1. Is §2 within the D6 adopt ruling (lab-only file, no upstream line), so that it needs no operator ruling?
2. Is the §3 table complete for `send`? Does any row leak server or address text after the change?
3. C2 (§5): accept "no lab redaction + operator item", or require something now?
4. Log design (§2.1): the level split, the body bound, the logger-nil safety.
5. Do the pins Q1-Q9 cover the cells, and does each mutant bite?
6. Were the r1 dispositions F1-F6 applied in enum r2 (§1 S1, S3, S4, S14, S20, S21; §2; §6 withdrawn)?
