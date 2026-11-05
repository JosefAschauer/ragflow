# Review r2 (final) — vg_followup_design.md v2 (HEAD 9dbccf0ba), TIER complex
Reviewer: codex gpt-6-astra (profile: default) + main-reviewer verification and additions
Codex raw: /tmp/claude-1000/-home-jo-rf-ragflow-go/5425d45e-6d2e-44de-9f12-9d61aefd5aad/scratchpad/codex_r2.out (report from line 6657)

Fold: F1 F3 F4 F5 M1 M3 M4 M5 M6 M7 M8 M9 M10 FOLDED; F2 PARTIAL (N1, N2); M2 PARTIAL (N3).

R2-1 High  N1  derived due vs snapshot_ms on non-success builds (crash/lease loss/contended/failure). VERIFIED (design text). regression.
R2-2 Med   N2  RemoveIngestionTasks deletes a COMPLETED task without purge -> derived evidence lost (handler/document.go:1514; ingestion_task_service.go:520-560; dao/ingestion_task.go:139-149). VERIFIED. regression.
R2-3 Med   N3  failed/timed-out purge leaves inputs partly removed; purge lock is free; gate snapshots the moved token (purge.go:107-116; document_crud.go:290-298; fork_document.go:318-330 sweep selects FAILED/STOPPED only). Plus: purge lock taken after object removal. VERIFIED. regression (claim), partial-purge itself pre-existing.
R2-4 Low   V3/V4 stand-in client timeout must exceed IndexBudget wait + margin; release CollectionLock on handler ctx end. VERIFIED (sidecar.go:43,220). regression (spec gap).
R2-5 Low   dataset-delete vg1 delete unfenced, no token move for 0-doc datasets (crud.go:487-600). VERIFIED order, impact SUSPECTED. regression (spec gap).
Clean: update_time set on MarkCompleted (Go ms clock, base.go:36-39,101-117; dao/ingestion_task.go:63-75); no post-COMPLETED bumper found; importer COMPLETED rows trigger first sweep; no lock-order cycle; lease loss stops gateway mutations (gateway.go:302-310); no WriteTimeout on gateway server.
Verdict: NEEDS FIXES (cap reached; operator decides).
