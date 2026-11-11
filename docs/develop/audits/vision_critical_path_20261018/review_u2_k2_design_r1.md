Reviewer: codex gpt-6.1-sol (profile: default), each finding re-verified in-model; DB claims verified in-model (codex's docker probe was denied)
Raw codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex_u2k_design_r1.out

## Impact checked
CodeGraph initialized; codex used codegraph explore/node/callers; in-model: codegraph callers holdLargeSource (Runner.Run runner.go:274, EnrichmentBackfill.Queue enrichment.go:786), codegraph node Sidecar.Plan (sole caller Runner.run runner.go:307; impl ProcessSidecar.Plan sidecar.go:161 = a child process), codegraph callers GetMaxDocumentUploadBytes (readFileHeaderBytes document_upload.go:451, UploadWebDocument :291, test). ChildBudget.enter/tryAhead (Runner.run, lookahead.fill), NewIngestor/consumeLoop/PullMessage, NatsEngine.ensureConsumer (InitConsumer, recreateConsumer). No code changes in scope.

## Findings
F1 High   U2-U5 harness: reusing out/m-mixed keeps stale stop/keeper_stop/watchdog_stage1 -> sampler, keeper, watchdog exit at once (watchdog.sh:8, sampler200.py:32, keeper.sh:10); control runs with no watchdog, run_m.sh:34 then aborts. Option (a): analyze_u2m.py:13-14 KeyError on a new doc id. Fix: fresh OUTDIR as an explicit delta; analyzer size input. VERIFIED.
F2 High   U2->U3: keeper target 1 frees no worker (keeper.sh only admits when active<target); both K=2 workers stay busy, large waits, "gate line within 60 s" fails into U3's own failure state. Fix: control at target 1+look-ahead, or stop one control doc and see it terminal before admission. VERIFIED.
F3 Medium Pass rule (:185) and U5 (:182) scale whole P by 1.0706; :128 and gate design F8c (:114) scale only the increment (anon+shmem, analyze_u2m.py:151-155). Fix: one equation. VERIFIED.
F4 Medium U4 / re-admission step 4: "ledger rows = 2 x ranges" wrong; one row per range (runner.go:361); M had 128 rows for 128 ranges. Fix: ranges rows, 2 x ranges steps. VERIFIED.
F5 Medium Mechanism (a): min(K+1,5) is a steady-state range-phase count, not a peak bound. Plan child spawns before Children.enter (runner.go:307 vs 384); enter cancels look-aheads without waiting (budget.go:50-63). M-mixed had 6 children ~60 s right after large admission (338 samples; nonreclaim max there 14.21 GiB). At K=2 the transient still stays at 3 (only 2 runs), so the K=2 prediction is unaffected; K=4-is-no-op holds for the steady state. VERIFIED (6-child attribution to the large plan child: SUSPECTED).
F6 Medium Variants (:160): load mix changes too (M treatment = DL1,DL4,DL5,DL6,DL7 mixed; M-K2 = DL1-DL4 heavy). Not single-variable vs M; fine as an absolute K=2 feasibility test against 16 GiB. Fix: say so. VERIFIED.
F7 Medium U1 option (a) raises MAX_DOCUMENT_UPLOAD_SIZE on api with no restore step in U6/Restore. VERIFIED.
F8 Low    U1/hard fact 3: a third path exists without the api env change: file-manager upload (cap = multipart 1 GiB, file_upload.go:22-25,87) then LinkToDatasets (file2document.go:82, no size check seen). Same path means the 128 MiB cap does not bound "uploads meanwhile". SUSPECTED (not run end to end; fork admission of a linked doc not checked).
F9 Low    Restore K=5 (:209) returns to the configuration M failed (17.41 with large; heavy control 18.2 alone); large docs from the syncer (f9478b05, c804462f are webdav) bypass the upload cap. Pre-existing, not a regression; register/operator note. VERIFIED.

## Verified clean
budget.go:91 tryAhead runs+calls+1<=limit; runner.go:384 enter for every run; lookahead.go:88 nil above largeSource; ingestion_service.go:224 workerQueue K, :237 kcConcurrency=maxConcurrency, :351-405 pull after a worker is free, Nack on interrupted handoff; nats.go:259-298 consumer has no K; PullMessage=PullMessages(ctx,1). Upload cap 128 MiB on local+URL routes. Arithmetic: every table row reproduces (C(5) 14.65 printed 14.8 and 18.5 printed 18.3: rounding/R, immaterial); residual.py reproduces 17.41/14.51/2.90 and 18.20/15.58/2.62. DB: 69f1d25c and f9478b05 same size, 1 distinct content_hash; a6b6a296 289,326,861 B in "Psychology", fork-python-v1. Amendment is labelled an operator decision and states that K=2 fails by arithmetic without it: honest.

## Verdict
SHIP WITH FIXES (design): F1, F2 block execution; F3, F4, F7 must be fixed before run; F5, F6 are wording of the claim; F8, F9 operator notes.
