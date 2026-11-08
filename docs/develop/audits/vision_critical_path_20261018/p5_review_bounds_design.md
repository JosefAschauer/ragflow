Reviewer: codex gpt-6.1-sol (profile: default) + in-model verification of every finding

## Impact checked
- Codex: codegraph impact/callers/callees for ProcessSidecar.Enrich, validEnrichRequest, read_enrich_request, MAX_OBJECTS, MaxObjects (unresolved by CodeGraph; Serena covered it), maxSource, maxRequest, maxIndexRequest, MAX_SOURCE.
- Verifier: grep (literals) of MaxObjects/MAX_OBJECTS/ObjectKeys over internal/ and vision_sidecar/*.py: enrich-mode count sites are exactly forkrun/enrich.go:239, visioncanonical/enrich.go:157, canonical_enrich.py:89. Gateway objectKeys map (gateway.go:299-301) has no count guard; read only by visiongateway.go:465 (GET) and enrichment.go:439 (exists). Enrich result does not echo keys. Limits.valid (transport.go:121) still requires MaxObjects>0.

## Findings
F1 U2 High BLOCK VERIFIED: measurement cannot prove the claim. Measures 270 MB alone, approves 512 MiB beside four others; no concurrent-large control. Run holds raw source + base64 for the whole task (runner.go:254-264), ranges sequential (runner.go:340) but different docs on 5 workers are not gated (canonical calls take no lease); the four large PDFs re-admitted together run concurrently. Plan also carries the source, incl. the marker goroutine (fork_enrichment.go:223 -> enrichment.go:776-784) outside the 5 workers.
F2 U2 High BLOCK VERIFIED: cgroup memory.peak does not exist on this host (kernel 5.15.0-191; ingestor /sys/fs/cgroup lists memory.current, no memory.peak; added in 5.19). Measurement method unexecutable as written. Use sampled memory.current + VmHWM / rusage maxrss of the sidecar process.
F3 ENUM-SRC/U2 High BLOCK VERIFIED: /tmp tmpfs size=1g (compose.go-app.yml:17-18, live ingestor confirms 1.0G) missing; read_only root so it is the only scratch; RLIMIT_FSIZE 4x=2 GiB exceeds it (bootstrap comment :288-289 'never beyond the /tmp tmpfs' breaks); tmpfs pages are charged to the 20 GiB cgroup. Docling materialises the source to /tmp/docling (bootstrap:303, docling_parser.py:1361-1366). Whether the TCM parse path uses Docling: SUSPECTED.
F4 ENUM-SRC Medium VERIFIED: missed derived caps: ChatModel.InputLimit = maxIndexRequest (runner.go:638, enrich.go:194) -> LLM cache GET/PUT body read limit (llmcache.go:154-158, 168). Follows formula; impact unreviewed.
F5 ENUM-SRC Low VERIFIED: stale '128 MiB' prose to move with the value: forkrun/sidecar.go:28-29, canonical.py:18.
U1: SHIP. No additional enrich count site, pin or golden. Count never bounded panel puts. Byte bound runs after Go map/validator allocation (bounded by request size anyway).
Tree note: tracked changes appeared in the worktree during the run (vision_sidecar/vendor/deepdoc/vision/ocr.py etc., mtimes 13:53-13:54; ocr.py after Codex exited) - not from this review; another session.
