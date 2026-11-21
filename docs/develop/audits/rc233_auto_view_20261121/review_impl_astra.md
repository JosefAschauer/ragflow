# RC-233 astra review (concurrency/lifetime) — final
Reviewer: codex gpt-6-astra (profile: default), exit 0, findings verified in-model.
F1 Low/test: probe_cache_test.go:343-344,353-354 TestSymbolMapsCacheRefreshAfterFailure reads inFlight() after release already closed -> refresh can clear the flag first -> false Fatal. Fix: keep release open until inFlight captured, then close.
F2 Low/test: fork_eval_test.go:541-549 200ms bounded-negative window as single-flight proof; can only false-pass. Fix: drop (route pin :287-293 proves single flight by channel identity) or keep as smoke, not as the pin.
Production: no defect. Single flight, stop lifetime, generation guard verified clean.
Verdict: SHIP WITH FIXES (test-only).
