# Implementer brief: WP17 U10, D6 source fix in `internal/engine/qdrant` (2026-12-09, lead)

## Hard facts (lead-verified this session)
- **Worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `b065f0417` (U11), not pushed. Work and
  commit **there**. Do not create another worktree. Do not push. The main checkout `/home/jo/rf/ragflow_go` is the
  pre-merge lab tree: do not edit code there (this brief and the review files live there; only read them).
- **The design is fixed and reviewed** (sol r2 approve with changes, r3 applied, review cap reached):
  `/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u10/d6_rereview_amendment.md`.
  Read §2.1 (shape), §3 (every `send` return, with the r3 paragraph on reply-decoded values and `:263`), §6 (pins
  Q1-Q9, Q7b, Q7c, the `getchunk_missing_test.go:72` rewrite) and §7 (impact step and records). Implement exactly
  that. Failure states: PLAN §7 U10 row (`.../wp17_merge_plan_v110_20261207/PLAN.md:339`):
  (a) a reader of `Body` or a caller that matches Qdrant text turns up in impact: stop and report, no code;
  (b) a pin's mutant survives: strengthen the pin;
  (c) the `common` import makes a cycle: stop and report.
- **Code as of `b065f0417` (lead-read):**
  - `internal/engine/qdrant/connector.go`: `StatusError{Method, Path, Status, Body}` at `:40-49`, `Error()` prints
    the body. `send` at `:84-152`; `u.Path` (`:87`) is base prefix + operation path; the `StatusError` today takes
    `Path: u.Path` (`:121`). `CheckRedirect` refuses at `:73`. `NewClient` sets a 15 s default timeout.
  - `internal/engine/qdrant/chunkstore_update.go:263`: `fmt.Errorf("Qdrant payload batch on %s: status %q", name, r.Status)`.
  - The package already imports `ragflow/internal/common` (`chunkstore.go`, `chunkstore_search.go`, `docengine.go`),
    so (c) cannot occur; the build still confirms it.
  - `common.Warn` / `common.Debug(msg string, fields ...zap.Field)` return when `common.Logger == nil`
    (`internal/common/logger.go:305-316`).
  - The only `StatusError{` construction in `internal`, tests included, is `connector.go:121` (raw grep
    `(^|[^A-Za-z])StatusError\{|qdrant\.StatusError`). The only `.Body` of a `StatusError` read is its own `Error()`
    (`:48`); every other `.Body` hit in the package is a test fake's recorded request body (`call.Body`).
  - **`Path` changes meaning:** after U10 both types carry the operation path (the `target` part before `?`), without
    the endpoint's base prefix. Today `:121` passes `u.Path` (prefix included). Q6's second mutant tests this.
  - `getchunk_missing_test.go:72` asserts `qdrant POST /collections/ragflow_t1/points: HTTP 500: boom`. A raw grep
    of every `_test.go` in `internal` for the other old texts (`Qdrant status`, `invalid Qdrant response`,
    `returned false result`, `did not complete`, `payload batch on`, `HTTP [0-9]+: `) finds no other assertion on
    Qdrant client text (the hits are unrelated: anysearch, oauth2, agent events, "task did not complete").
    **Rule:** a test that only asserts an old Qdrant text gets rewritten and listed in the report; a non-test caller
    that matches the text is fail state (a).
  - No test in `internal/engine/qdrant` calls `t.Parallel()` (raw grep: 0). Q8 swaps the global `common.Logger`,
    so Q8 must not call `t.Parallel()` either.
  - CodeGraph for the worktree reports "Index is up to date" (lead, this session).
  - `forkrun/enrich_failure.go:72` uses `errors.As(err, &net.Error)`; `RequestError.Unwrap` must keep that working.
- **Class strings** (fixed): `transport`, `timeout`, `response read`, `invalid response`, `status not ok`,
  `operation not completed`. `Error()` texts: `qdrant <Method> <Path>: HTTP <Status>` and `qdrant <Method> <Path>: <Class>`.
  Timeout class when the `*url.Error` reports `Timeout()`. `:263` text: `Qdrant payload batch on <name>: not completed`,
  the status value goes to the log (Warn, truncated like the body).
- **Log:** once per failure, in `send` (and at `:263`), via `common.Warn` / `common.Debug` with zap fields method,
  path, status (if any), class, cause, and for non-2xx / envelope failures the body prefix. Body and cause as
  truncated strings bounded by one named constant `logBodyBytes = 4096`. Debug for a `StatusError` with 404 or 409,
  Warn for everything else. The order of checks in `send` is unchanged (status check stays after the read and size
  checks). `:93`, `:99`, `:111`, `:118` stay unchanged.
- **Runner:** `/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh`.
  `WT=/home/jo/rf/ragflow_go-wp17 bash <runner> test ./internal/engine/qdrant/... -v`; the full unit tier is
  `WT=… bash <runner> test ./... -v` (baseline at U4: rc 0, 189 `ok`, 0 FAIL/panic, `inputs/u4/m3_impl.md:20`;
  count `ok` lines and `FAIL|panic` lines from the log); the build is `WT=… bash <runner> build --go`. Never raw `go test` / `go build`. The test runner is `--network none`: inject DNS/dial failures via the
  `http.Client` transport, never resolve. Mutants: read-only overlay of a mutated copy of the whole file via
  `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/internal/engine/qdrant/<file>.go,readonly"`, so nothing in
  the tree needs reverting. Put mutant copies and logs under `/home/jo/rf/ragflow-go-lab/build-wp17/u10-work/`.
  Redirect long output to files there, then read the tail.
- **Help check after the build:** the binary lands in `/home/jo/rf/ragflow-go-lab/build-wp17/bin/ragflow_server`.
  For each of `--api` and `--ingestor`:
  `docker run --rm --network none --read-only --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build-wp17/bin,dst=/b,readonly --entrypoint /b/ragflow_server ragflow-go-lab-app:local <mode> --help`
  (exit 1 plus the usage text is the intended help exit; a crash before `main` or a missing-library error is a
  failure). The linker is the builder image's `ld.lld` (`build.sh:2052-2060`): record
  `docker run --rm --entrypoint ld.lld ragflow-go-lab-builder:local --version` (must not be LLD 18).
- **Tools:** CodeGraph is indexed for the worktree: `codegraph callers|callees|node|explore <sym>` from
  `/home/jo/rf/ragflow_go-wp17`. Serena `find_referencing_symbols` for method values. Serena activation can rewrite
  `.serena/project.yml`: its md5 must stay `d6814b433ff906ebda80e2aa1a5791a7` in the worktree; restore it if changed,
  and never stage `.serena/` or `.codegraph/` (no `git add -A`).

## Steps
1. **Impact (amendment §7.1), before any code.** `codegraph callers send` and `request`; Serena
   `find_referencing_symbols` on `StatusError` and on its `Body` field; re-run a grep over `internal` for
   `*url.Error`, `url.Error`, `net.Error`, `net.OpError`, `DNSError` used on errors that can come from the Qdrant
   client, and for string matching on engine errors (`strings.Contains(err.Error()`, `err.Error() ==`). Known and not
   a stop: `document_dataset_update.go:146` matches `"3022"` (an Infinity code). Any reader of `Body` or matcher of
   Qdrant text → fail state (a).
   **S1 C2 check (amendment §5):** identify sink S1 from `inputs/u10/enum_u10.md` §1, trace its DB-text (MySQL/GORM)
   producers by call path, and report whether the lab router is S1's only DB-text producer. Report only; no code.
2. **Code:** `connector.go` (`StatusError` without `Body`, new `RequestError` with `Unwrap`, `send` per §3, the log,
   `logBodyBytes`) and `chunkstore_update.go:263`. Keep it minimal; doc comments state behaviour only.
3. **Pins:** Q1-Q8, Q7b, Q7c as new unit tests in `internal/engine/qdrant` (one new file, e.g.
   `send_errors_test.go`); Q8 installs a zap observer core into `common.Logger` and restores it with `t.Cleanup`.
   Rewrite `getchunk_missing_test.go:72` to the new text, keep its `errors.As` status check, add that `boom` is
   absent. Q9 = the existing `getchunk_missing_test.go` and `vision_quantization_test.go:204` stay green.
4. **Mutants:** every mutant in §6's table, each run against the pins it targets (Q9's mutant against the existing
   consumer tests). Every mutant must turn red; a survivor → strengthen the pin (fail state b) and re-run.
5. **Records in the same commit:**
   - `docs/develop/go_lab_rebase_prompt.md` L17 (`:834`) gains the line: "the Qdrant client returns no server text,
     host or address; the detail is logged at the client (D6, U10)".
   - L108 (`:4857` ff.), the line `- D6 error-text redaction: owner U10.` becomes the D6 note: sinks adopted; C1
     closed at source in `internal/engine/qdrant` (`send` and the payload-batch status); C2 (MySQL server text) an
     operator item; X1-X4 registered (RC-611 closes with U10; RC-612, RC-613 stay).
6. **Verify:** `test ./internal/engine/qdrant/...`; the full unit tier; `build --go`; then help for `--api` and
   `--ingestor`, `ld.lld` checked.
7. **Commit** on `wp17/merge-v110`, one commit with the code, the tests and the two doc edits. Message:
   `fix(wp17 u10): D6: Qdrant client returns no server text (StatusError without Body, RequestError); client log; pins; L17/L108`.
   Author: the repository's configured git user. End the message with:
   ```
   Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
   Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
   ```

## Report
Write it incrementally to `/home/jo/rf/ragflow-go-lab/build-wp17/u10-work/report_u10.md` and return it: the commit
id; the impact result (callers, `Body` readers, error-type and text matchers, the S1 C2 answer with file:line per
hop); a table of every `send` return before → after; every command with its rc and counts (ok/FAIL); a mutant × pin
matrix with red/green; the `.serena/project.yml` md5 at the end; open risks. Report any failure as UNIT, VERDICT,
REASON, EVIDENCE, SCOPE.
