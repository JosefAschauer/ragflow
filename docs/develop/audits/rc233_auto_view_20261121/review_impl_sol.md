# RC-233 implementation review (sol, regular tier) — in progress

Codex gpt-6.2-sol running in background -> /tmp/ragflow-go-codex-review-rc233-sol.out

## Impact checked (own, codegraph CLI in /home/jo/rf/ragflow_go-rc233)
- GetCoverage: router.go:372 (GET /:dataset_id/coverage) + test route only.
- StartCoverage (handler): router.go:371; jobs.Runner.StartCoverage via ForkEvalJobs (unchanged).
- ForkEvalMaps: ForkEvalHandler.Maps only; production writer internal/server/api/fork_eval.go:103 `h.Maps = gw.probe.maps` (*route.SymbolMapsCache); only constructor fork_retrieval.go:228.
- SymbolMapsCache.Cached: Get (probe_cache.go:53), handler autoCoverageMap; tests.
- RefreshAsync: handler autoCoverageMap only; tests.
- selectAutoMap: StartCoverage, autoCoverageMap.
- startedAt: deleted; no remaining caller (codegraph: not found).
- useCorpusCoverage: CorpusGaps index.tsx:139,140 only. getCorpusCoverage: hook + service test only.
- StartupBudget: pool config validation rejects <=0 (worker/pool.go:150), default 120s -> RefreshBudget never 0 in prod.
- No lab sidecar coverage_api route (grep vision_sidecar).

## Own observations so far
- Server five answers, named invariance, R2 unchanged: conform (fork_eval.go:222-339, 363-384).
- Web: TanStack 5.90.14 #updateRefetchInterval gates on resolveEnabled===false (queryObserver.js:211), so the disabled `named` observer on the '' key (selectedMap==='') never polls; W5 livePollers matches that.
- CANDIDATE F1 (Low/Medium): R3 Auto now runs Detect on every 3 s poll. Detect returns nil on a doc-meta read error (symbols.go:72-75) -> Select zero reason -> R3 answers status none + auto_error with no auto_ready -> the web stops polling a RUNNING Auto run and shows a config error until reload/switch. New consequence of the diff (pre-existing root = RC-237 Detect meta error cause).

## Codex sol result (EXIT 0, profile default): SHIP WITH FIXES, 4 pin findings
Verified against snapshot rc233.diff (md5 b79d20d0...):
- F2 G6d flake (release closed before inFlight read) — VERIFIED Medium. Live tree already changed (hold-then-release) after snapshot.
- F3 G6b 200 ms negative window — VERIFIED as weak, false-pass only (not flaky) -> Low. Live tree already replaced it.
- F4 G4 accepts Select zero reason (zero text lists "Available maps: ['music', 'tcm']", symbols.go:141-142) — VERIFIED Low.
- F5 W6 lacks hidden-Auto auto_ready:false cell — VERIFIED Low (missing cell, not a code defect).
- F1 (own) Detect-per-poll transient error ends polling of a running Auto run — VERIFIED Low, root in RC-237.
Final verdict: SHIP WITH FIXES (pins only + F1 to register); live lab smoke gate still open.
