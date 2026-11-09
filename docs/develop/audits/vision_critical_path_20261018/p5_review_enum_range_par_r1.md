# Review: p5_enum_range_parallelism.md — final
Reviewer: codex gpt-6.1-sol (profile: default) + independent in-model verification
Verdict: NEEDS FIXES
F1 High §1/§5/Q2 MISSING: Docling working copy /tmp/docling/<source name> shared by all children (canonical_bootstrap.py:292-307; docling_parser.py:1363-1374, 1528-1536) -> concurrent same-doc ranges overwrite/unlink each other's file; 1 GiB shared tmpfs (canonical_bootstrap.py:224)
F2 High §3 WRONG/MISSING: ledger chunk_ids written/read/restored by index gateway (forkindex/state.go:128-184, 252-284; sql.go:47-75; fork_document.go:98)
F3 High §1/§3/Q4 MISSING: index teardown: drain, compensation (journalled point deletes, gateway-put object deletes, checkpoint restore), skipped on drain failure/lost lease (sidecar.go:245-308; state.go:252-331); rollback object delete route (state.go:188-210)
F4 Medium §1/Q1 MISSING: shared identities across ranges: chunk id ordinal "from_page:index" (chunk_service.py:244,283-285; chunk_identity.py:22-37); vision page unit id per page (task_executor.py:1495-1498); TOC id content+doc (task_executor.py:2343, forkindex/toc.go:63); object key reuse (store.go:73-77)
F5 Medium §1 MISSING: vision PutObject inventories during index (runner.go:672-690); GetObject reads; settings record readers
F6 Medium §2 MISSING: purge fence/detach mutex (purge.go:166, 224), doc metadata lock doc_metadata_<doc> fail-open (doc_state.go:90-96, metadata_lock.go:18-24), counts FOR UPDATE (document_crud.go:158)
F7 Low §4 WRONG: equal-bound collision under-counts (progress_tracker.go:57-62,97-111); lifecycle rows persisted (progress_sink.go:168-171)
F8 Medium §7 MISSING: large_source_test.go:112-147 exact sequence; record_manual_test.go:110-120 (manual); runner_test.go:366-370 record/put pairing; settings_fence_test.go:74-92; fakes unsynchronised (runner_test.go:71-125,173-209)
F9 Low §6 WRONG: production finished = no task in 0<=p<1 (document_service.py:1723-1785)
F10 Low trailing para WRONG: 125 s is a mean upper bound (run2/run.md:219-225), not per range
F11 Low §5 MISSING: canonical children GPU/model/cgroup/tmpfs sharing (canonical_bootstrap.py:242-308)
