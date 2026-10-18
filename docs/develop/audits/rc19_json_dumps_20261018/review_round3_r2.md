# Review round 2 (cap) of round3_design.md v2 (58c683e10) — working notes
Codex gpt-6-astra (default profile): scratchpad/codex_r3_r2.out, exit 0, verdict REJECT, 5 findings. Tree unchanged.
r1 disposition (Codex, checked): C1-C5, O1-O3, O5-O11 resolved in design; C6 partial (F1); O4 partial (F4).
Verified findings:
- F1 High: status record only via atexit; Go kill = SIGKILL (process_linux.go:17), external kill (TERM/KILL) skips atexit; E2 kills the E1 pool workers that served W3/W4 -> drop count lost. VERIFIED.
- F2 High: header written only on json_encode load; validate never loads it (canonical_validate.py:229-244, design :106) -> E1 gate "each new pid has an armed header" cannot pass; plan may be the same (probe P). VERIFIED.
- F3 High: kill of a busy worker fails the in-flight call (process.go:282-296 ErrCrashed; pool.go:298 no replay); pool respawns (pool.go:191-219). Also E2 must wait until every W3 canonical.py task finished (later tasks start unarmed -> no header). VERIFIED.
- F4 Medium: C1-live order ambiguous (E1 on before E2 off); DeepDOC re-parse nondeterministic (go_migration_execution.md:93-98, global RNG, seeds removed) -> chunk-id equality fails without any detector effect. VERIFIED.
- F5 Low: one sentinel content for all of E1 -> workload field cannot separate W3/W4; mode partitions them (W4 = query only), so derivable, but the record's workload field is the epoch id. VERIFIED (downgraded from Codex Medium).
Own:
- F6 Low: "mode recorded at isolate() into a detector-owned module global" vs "imports rc19_detector only at json_encode load": detector not loaded at isolate. Resolved by F2 fix (isolate imports the detector when sentinel exists). VERIFIED.
- F7 Low: sink dir creation unspecified; concurrent mkdir -> FileExistsError outside the OSError-only write guard would crash; W1 host bind under --user 0:1000 --cap-drop ALL (README:168-169) needs gid-1000 write (no DAC_OVERRIDE). C0 would fail loudly. VERIFIED (code), dir mode SUSPECTED until run.
- F8 Low: C0 "without sentinel" needs a fresh interpreter (install is import-time once per process); W1's entrypoint writes the sentinel for the whole run. VERIFIED (design text).
- F9 Low: claim 4 "only the exception type depends on the patch": a raised:TypeError from the fallthrough (json_encode.py:74) is the same type stock raises -> no dependency at all; only ValueError (NaT strftime) differs. VERIFIED.
- F10 Low SUSPECTED: multiprocessing spawn children (canonical_bootstrap.py:237-243) have no VendorFinder/header; not enumerated as processes.
Checked clean: site/explicit implementable (dumps frame -> f_back; partial adds no frame; json_encode.py:79 is the immediate caller); /tmp read/write/mkdir allowed by audit hook (:129-135, hook at :233 before vendor imports); atexit runs on canonical.py SystemExit (:438) incl. caught SIGALRM deadline; ps exists in api/ingestor containers; Go respawns killed workers.
Verdict: ACCEPT-WITH-CHANGES (Codex REJECT); changes bounded, listed in report.
- F11 Low: sink keyed <pid>.jsonl, O_APPEND; container pid reuse (pids_limit 512, compose.go-app.yml) over E1 of one-shot tasks appends a second process into one file; key by pid+starttime.
Exact changes: see final report (SubagentHandback).
