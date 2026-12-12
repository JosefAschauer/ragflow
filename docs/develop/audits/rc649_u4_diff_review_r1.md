# RC-649 U4 diff review, round 1 (2026-12-12)

Reviewer: codex gpt-6-astra (profile: default), Codex 0.177.3, `codex exec -s read-only`, run from
`/home/jo/rf/ragflow_go-rc649`. Exit 0, ~109k tokens. Tree unchanged afterwards (`git status --short`: only the
untracked `.codegraph/`, `.serena/`); `.serena/project.yml` md5 unchanged (26876eb1…). No Serena, no test runs.
Scope: `8ab68ee146..dc1762d38d` (747-line patch). Every finding below was re-read against the code by the
reviewing agent (Claude) before recording.

## Impact checked

CodeGraph initialized in the worktree; Codex ran `codegraph callers/callees/impact/node` for each symbol.

| Symbol | Callers / writers / readers |
|---|---|
| `commitWikiContributions` | only `processBatch`, `consumer.go:875` and `:1294`. Writes contribution-store `Put`/`Delete` (`wiki_contribution.go:442-460`); no direct SQL. |
| `withWriteLock` (`consumer.go:444-451`) | `processBatch` (all locked writes incl. the two new sites), nav upsert/removal (`:2009`, `:2034`), scoped Wiki cleanup, tests. Token compared inside the scheduler callback, then `fn`. |
| `processBatch` | production caller `processClaim` (`consumer.go:335`); test helpers. |
| `WithDatasetLock` | `withWriteLock`, `RebuildDataset`, `WithDatasetRewriteLock`. MySQL: row `FOR UPDATE` held for the whole callback (`scheduler.go:388-404`); fake: per-row mutex not taken by `Claim`. |
| `claimRow` | MySQL `Claim` and `TryClaim`; same row `FOR UPDATE` (`scheduler.go:416`). |
| `flushArtifactVersion` | local closure, not a CodeGraph symbol; traced via `withArtifactVersionBatch` (`consumer.go:689-690`) to `artifactVersionBatch.flush` (`wiki_page_version_batch.go:126`): history recording only. |
| `TouchClaim` (added by the agent) | heartbeat goroutine in `processClaim` (`consumer.go:309-327`); `UPDATE ... WHERE dataset_id AND claim_token` on the same row (`scheduler.go:801-816`). |

## Findings

No verified U4 implementation defect.

UNIT: U4 completion-path exclusion pin (`:1294`)
VERDICT: Low, VERIFIED coverage gap (not a code defect)
REASON: K1, K4 and K4m arrange the takeover before worker 1's token check, so a check-then-commit mutant at `:1294`
(empty locked callback, commit after the lock) passes all three; K5b proves row-lock exclusion only at the `:874` exit.
EVIDENCE: `rc649_fence_test.go:328-357` (K1), `:446-482` (K4); `rc649_fence_mysql_integration_test.go:54-92` (K4m),
`:134-217` (K5b uses a delete-only batch and `store.onDelete`).
SCOPE: tests only. Either record the gap or add K5c (clone of K5b on the completion path with an `onPut` hook in
`recordingStore`).

UNIT: U4 lock hold vs heartbeat (agent addition; Codex did not raise it)
VERDICT: Low / informational, VERIFIED, pre-existing pattern
REASON: the heartbeat's `TouchClaim` is an UPDATE on the same scheduling row, so it waits while any locked callback
(now including the commit) holds `FOR UPDATE`; if that wait exceeds the MySQL lock-wait limit the touch errors and
`processClaim` exits `exitLostHeartbeat` even though the batch completed. U4 adds at most ~32 store operations to a hold
that already covers `WriteMerged`/`ProjectWikiGraph`, so the risk is not new in kind.
EVIDENCE: `scheduler.go:801-816`, `consumer.go:318-325`, `:342-346`; batch bound `scheduler.go:233` (`defaultClaimBatch = 32`).
SCOPE: none for U4; note only.

## Killed or downgraded findings

- K2 exercises the wrong exit: killed. Seed is page-less (`rc649_fence_test.go:370`) and worker 1's deduper factory
  count is asserted 0 (`:395-397`).
- K5b's changed lease-expiry timing weakens the proof: killed. Expiry precedes worker 1 (`mysql_integration_test.go:151-153`);
  expiry does not clear the token, so worker 1's locked writes still pass; the Claim starts while `Delete` is blocked
  inside the transaction and is observed in `performance_schema.data_lock_waits` (`:180-196`, query
  `rc649_order_mysql_integration_test.go:106`, table `knowledge_compile_docs` = `KnowledgeCompileDataset`).
- Deferred history flush needs a fence: killed (§2.4 D5; history-only).
- New MySQL lock order in the commit: killed. Engine `Put`/`Delete` only; the Qdrant router may do a profile lookup
  but no locking write was traced.

## Named questions

1. Fences: yes at both sites. Token compared inside the row lock before any `Put`/`Delete` (`consumer.go:444-451`,
   `scheduler.go:388-404`); error branches return immediately; `classifyExit` maps `errClaimSuperseded` to
   `exitSuperseded` and only `exitAck` acks (`consumer.go:244-257`, `:351`). No new MySQL lock order. Deferred
   `flushArtifactVersion` correctly unfenced.
2. Coverage gap at `:1294`: Codex recommends recording it, not blocking. Concrete failure the gap allows: a future edit
   that checks the token under the lock and commits after it lets worker 2 claim and store v2, after which worker 1
   overwrites it with stale v1 (or re-puts a baseline after a rebuild's `ClearDataset`). Likelihood: low near-term
   (requires moving the call out of an explicit callback). Agent note: K5c is a cheap clone of K5b's fixture.
3. Pin truth: K1, K2, K4, K5a, K5b assert what their brief rows claim. Hold is once-guarded (`fired` set before
   blocking, `rc649_fence_test.go:61-71`), fires in the wrapper after the inner `WithDatasetLock` returns (`:99-105`,
   `mysql_integration_test.go:30-34`), worker 2 cannot be held. K5a reads `claim_token` and requires worker 2's before
   `hold.open()` (`:115-117`). K5b orders with one atomic sequence counter (`waitSeq < releaseSeq < o.seq`); its 20 ms
   poll and 20 s deadlines can only fail on a stalled runner, no false-pass path. K1/K4/K4m do not prove exclusion
   (Q2).
4. Lock hold: acceptable. Bound: ≤ 32 entries per claim (`scheduler.go:218`, `:233`, `:444`), so ≤ ~32
   contribution-store operations; each Qdrant op may be several HTTP requests (`internal/engine/qdrant/chunkstore.go:376`,
   `chunkstore_update.go:34`), per-request timeout from config, 15 s fallback (`internal/engine/qdrant/connector.go:142`,
   `internal/engine/backends_default.go:76`). `Claim`/`TryClaim`/`WithDatasetLock` add no timeout (caller ctx + MySQL
   lock-wait limit). `publishDocumentCleanup` has a 15 s budget (`internal/service/document/document_parse.go:573`)
   that a slow locked commit can consume while Publish waits on the row; heartbeat `TouchClaim` likewise waits
   (finding 2). Latency and live MySQL `innodb_lock_wait_timeout` not measured.

## Verdict

SHIP (Codex). Agent concurs: SHIP, with the `:1294` exclusion gap either recorded or closed by a K5c pin.
