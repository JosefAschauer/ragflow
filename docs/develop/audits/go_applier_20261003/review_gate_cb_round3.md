Reviewer: codex gpt-6.1-sol (profile: default)
(Codex raw output: /tmp/ragflow-go-codex-review.out; every finding below re-checked against the code by Claude. Codex did not modify the tree: git status unchanged, 25 entries.)

Scope: uncommitted working tree on spike/go-qdrant-rc1 (git diff, 630 lines) plus untracked internal/ingestion/forkindex/ and tools/golabforkindex/main.go. Light round-3 review: R1, R6, R3-R5 docs.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | internal/ingestion/forkindex/gateway.go:378-381, 538-556 (also state.go:207) | R1 not fully closed: a successful delete removes ids from `written` unconditionally, so an upsert of the same id that is still being forwarded can commit after the delete and is then missing from the compensation journal. Scenario: the sidecar's upsert of P times out on the client side, so the fork's insertion rollback sends a delete of P. The gateway's upsert forward may already have been received by Qdrant and still be parsing a 175 KB body, while the small delete is applied first. journalDeleted forgets P, then the upsert commits. Stop drains both handlers and Compensate returns success with P still stored. | Make the journal conservative: never forget ids on delete (Qdrant deletes are idempotent, so compensation can delete them again), or forget an id only when no upsert containing it is in flight. Add a deterministic test using the slow fake Qdrant from TestStopWaits: block the upsert, run the delete of the same id, release, Stop, then assert that Upserted() still contains the id. | VERIFIED by reading the code (both handlers and journal functions). The interleaving was not reproduced. The window is narrow but not prevented. |
| 2 | Medium | docs/develop/audits/go_applier_2026-10-03.md:263 | The audit says "the evidence logs are force-added", but index-trial.log, egress-negative-probes.log and gate-cb-builder-race-tests.log are neither tracked nor staged, and .gitignore:75 (`*.log`) ignores them. A plain `git add -A` commit would drop the evidence that the audit links. | Run `git add -f` on those three logs before committing (python-tests.log is already tracked). | VERIFIED (`git ls-files`, `git check-ignore`) |

## Non-blocking notes
- The goroutine in TestStopWaitsForInFlightMutationsAndRefusesNewOnes (gateway_test.go:~405) calls h.do, which can call t.Fatal from a goroutine that is not the test's. The 100 ms sleep is also timing-based. If the upsert is slow to be admitted, the test fails ("Stop returned...") rather than passing falsely, so it fails closed.
- Lock-lost path (main.go:129-154): `lost` fires when roughly 1 minute of the lease may remain. Stop can take up to 150 s and Compensate up to 120 s, so both can run after the lease has expired. Compensation only touches this attempt's point ids and task row, so this is acceptable for a lab gate. Gate D fencing should close it.
- When Stop fails (exit 4), the process releases the lock and exits without compensation. A rerun of the same document is still refused by requireFreshDocument (points or checkpoint present). Other documents can proceed. This matches the audit text.
- serveCheckpoint keeps g.mu held across its SQL read and write, which blocks journalIntent and checkDelete for that time. This is a performance issue only.

## Verified clean
- Stop/beginMutation: stopping and inflight.Add are serialized under stateMu, so no Add can race Wait after stopping=true. A second Stop call is safe.
- Every mutating path calls beginMutation before it forwards or writes: Qdrant mutation routes (gateway.go:356-361, before journalIntent and forward), state POST/PUT/DELETE (state.go:60), checkpoint PUT (state.go:125), object delete (state.go:165). Request bodies are read before admission, which is harmless.
- Lock ordering: endMutation is deferred first and runs after the deferred g.mu unlock in serveCheckpoint. main.go runs Stop, then server.Shutdown, then Compensate, then lock.release, and on Stop failure it releases and exits 4.
- R6: TestGatewayRefusesMalformedSchemaAndDuplicates covers duplicate keys, sizes 0/-1/1.5, payload not on disk, unknown tokenizer, an extra PATCH key, and a positive control. strictJSON rejects duplicate keys and checkCreate/positiveInteger reject the bad sizes, as the tests claim.
- Docs R3-R5: L13-L15 headings exist at go_lab_rebase_prompt.md:265/282/295. The "Third review" text matches the code (cancellation check under the admission lock; exit 4 on Stop failure). The execution-ledger checkpoint describes the scope accurately (no DocEngine, object store not wired). index-trial.log records SIGUSR2 exit 3.

## Tests touched
- gateway_test.go: TestStopWaitsForInFlightMutationsAndRefusesNewOnes, TestGatewayRefusesMalformedSchemaAndDuplicates (both new, unit tier, untagged, no external services).
- Not rerun by this review (Codex could not escalate; Claude made no runs). Relies on the invoker's recorded race log.

## Verdict
SHIP WITH FIXES. Fix #1 (one-line journal change plus a pinning test) and do #2 at commit time. Codex said DO NOT SHIP on #1. The defect is real, but it is narrow and the fix is small, so it does not require another full cycle.
