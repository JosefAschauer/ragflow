Reviewer: codex gpt-6.1-sol (profile: default), plus in-model verification of every finding and 3 additional verified findings

Scope: working tree on c1d6ce142 (tracked diff + untracked files), patch /tmp/ragflow-go-review.patch (5210 lines). Codex ran -s read-only, exit 0. Tree check afterwards: only docs/develop/audits/go_applier_2026-10-03.md changed during the review (outside the scope; concurrent caller edit, Codex was read-only).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (Codex: High) | internal/ingestion/forkrun/runner.go:271-280, sidecar.go:58 | Prior #1 only partly fixed. Status is read per range, but before the collection-lock wait (now up to 3h01m, fork_document.go:106) and before embedding. The fork reads it in insert_chunks, after embedding (chunk_service.py:328). A document disabled during the wait or during embedding is indexed available_int=1. The new 3h lock wait widens the window. | Read status after the lock is held (inside ProcessSidecar.Index after hold), or have the gateway re-read the status at its first insert. | VERIFIED |
| 2 | Medium | internal/ingestion/forkrun/runner.go:338-341 | Prior #5 only partly fixed. Two planned tasks with identical bounds still collide: pages=[[1,25],[1,13]] on 24 pages gives [0,12],[12,24],[0,12]. CreateLedger then fails with a PK error and the document ends FAILED. The fork gives each task its own uuid. | Hash the range ordinal i as well. Extend TestLedgerIDsDistinguishOverlappingRanges with equal bounds. | VERIFIED (Codex in-memory repro; logic checked) |
| 3 | Medium | vision_sidecar/canonical_bootstrap.py:155 vs canonical.py MAX_SOURCE, fork_document.go:37 | MAX_SOURCE was raised to 128 MiB on both sides, but isolate() keeps RLIMIT_FSIZE at 64 MiB. Docling writes the source to /tmp/docling (docling_parser.py:1344-1353). For a 64-128 MiB PDF the write raises EFBIG (Python ignores SIGXFSZ), by_docling re-raises it (naive.py:335), and the admitted document FAILS. Rebase prompt L22 says "128 MiB on both sides". | Set RLIMIT_FSIZE >= MAX_SOURCE plus headroom (Docling also writes rotated copies), or keep MAX_SOURCE at 64 MiB and fix L22. Size the compose /tmp tmpfs (1g) to match. | VERIFIED |
| 4 | Low | internal/visioncanonical/caller.go:95-105 | The boundary regex `^canonical: ([a-z0-9_]{1,64})$` discards the sidecar's documented, already-sanitized runtime codes `runtime_failure:<Class>:<module>` and `missing_dependency:<name>` (canonical.py:324-346, README.md:44, test_canonical.py:449). Every exception raised in fork code, such as finding 3's EFBIG, reaches Go as a bare ErrProcess. | Accept the sidecar's own grammar, e.g. `[A-Za-z0-9_.:]{1,200}`. Add those cases to TestProcessFailureReportsOnlyABoundaryCode. | VERIFIED |
| 5 | Low (Codex: Medium) | internal/visioncanonical/caller.go:40-50 (also index.go:86-90, plan.go:63-67) | The refactor dropped HEAD's processCtx.Err() check after ValidateResult. If cancellation or the timeout fires during validation, Call still returns a result, contrary to CANONICAL.md:35 ("cancellation fail closed"). The impact is small: the runner's next ctx-bound step fails. The prior review's "preserved" note was wrong. | Re-check ctx.Err() after validation in Call, CallPlan and CallIndex. | VERIFIED |
| 6 | Low | internal/ingestion/forkrun/metadata.go:15-18; go_lab_rebase_prompt.md L21 | "Fold once == apply each delta in turn" fails when a stored scalar meets a later-range list. S={k:"s"}, d1={k:"p"}, d2={k:["q"]}: the fork yields ["q","s"]; fold-then-apply yields ["q","p","s"]. It cannot be observed today because the only producer is the whole-file outline. | Qualify the claim, or apply the deltas sequentially to the stored record in apply. | VERIFIED |
| 7 | Low | docs/develop/audits/go_applier_20261003/d6_lab.py:119-123 | `ingest` returns exit 0 for run FAIL/CANCEL ("4"/"2"), so a scripted acceptance step passes a failed ingestion. | sys.exit(1) unless run is DONE/"3". | VERIFIED |
| 8 | Low | internal/ingestion/forkrun/runner.go:329 | Prior #4's embeddingID is correct but has no pin test. | Add a test with TenantEmbdID set. | VERIFIED |

## Prior #1-#8 status
#1 partial (finding 1). #2 changed from FAILED-after-30s to waiting up to 3h01m, with whole-call serialization kept until D5, as documented in L22. #3 fixed and pinned. #4 fixed, unpinned. #5 partial (finding 2). #6 direction fixed and pinned with differing deltas; one residual edge case (finding 6). #7 fixed. #8 fixed and pinned.

## Verified clean
- AllowedBuckets removal: validate.go:32-33 requires AllowedBuckets to be empty under FreshDocument, which already restricts objects to Scope.KBID. The fake runs the real ValidateRequest (runner_test.go:64).
- Gate A pin TestCallFailuresReturnNothing is unchanged and still holds by construction. Stderr is captured within MaxStderrBytes, and only a regex-matched code is surfaced. Fork library output goes to /dev/null (canonical.py:381-383).
- Budgets: canonical 80 min, index 3 h and plan 150 s match the cited fork bounds. RLIMIT_CPU = wall × cpu_count. Go timeouts are wall + 60 s/60 s/20 s. Process-group kill is unchanged.
- Lease-loss mapping (sidecar.go:92, lease.go) does not wrap Canceled, and a user cancel stays Canceled. Upstream heartbeat (InProgress, 2 s) keeps the message during the long lock wait.
- compose.go-app.yml: external lab networks only, no ports, admin in network_mode service:api, read_only, cap_drop ALL, no-new-privileges. The sidecar mounts are ro, as isolate() requires.
- Rename: no missed data-store occurrences. The remaining `ragflow-go-lab` hits are the compose project, network and backup paths, and historical audits, which ledger lines 40-49 keep on purpose.
- NATS TTL retry: jetstream's default op timeout gives DeadlineExceeded. The loop stays bounded by its 15 s deadline, and other errors still fail.

## Tests touched
runner_test.go (per-range status, overlapping ids, fold, zero ranges, ValidateRequest fake), lease_test.go, caller_test.go (TestProcessFailureReportsOnlyABoundaryCode), kvstore_test.go, golabinfra test_probe.py. Codex ran golabinfra tests (21 passed). Go pins were not rerun by the reviewers.

## Verdict
SHIP WITH FIXES. Fix 1-3 before more live D6 runs (2 and 5 are one-liners). 4-8 can ride along.
