# RC-650 X1b diff review, Terra r1 (codex-code-reviewer)

Reviewer: codex gpt-6.1-terra, reasoning high (profile: default), per the operator's 2026-12-11 Terra rule named in the brief (agent default for TIER regular would be gpt-6.2-sol). Findings verified by the reviewer agent against the code.
**Brief violation (reviewer side):** the Codex run activated Serena over MCP (my prompt did not forbid it; `-s read-only` does not bind MCP servers) and created untracked /home/jo/rf/ragflow_go-rc650x1b/.serena/ at 15:20:50Z. Left in place (deleting it would be another worktree write). Untracked; it may trip a dirty-tree gate; stage by name, never `git add -A`.

Scope: worktree /home/jo/rf/ragflow_go-rc650x1b, `git diff 24c9540ebc..c3161c0704` (755de43abb RC-717 one-liner; c3161c0704 five integration pin files). Tests not rerun (lead evidence: 15 pins PASS, 14/14 mutants KILLED).

## Impact checked
- `maybeSplitCluster` (codegraph callers + impact, worktree index): callers `appendDocToCluster` (datasetnav.go:1806) <- `UpsertDoc` (:921); tests TestNavService_MaybeSplitCluster{_SplitsOverfull,RefusesUnidentifiableChild,ValidatesEveryChildFirst}, plus the new A54c pin.
- Every InsertChunks site in internal/service/nlp/datasetnav.go and its doc_id: :1076 nav_doc leaf under merged cluster, doc_id = in.DocID (:1069); :1130 new nav_cluster, doc_id = in.KbID (:1115); :1155 nav_doc leaf, doc_id = in.DocID (:1148); :1529 split nav_cluster, doc_id = kbID (:1509, the RC-717 line). No Go nav writer remains without doc_id. Other nav-type literals (grep level, not traced): knowledge_compile/writer.go reads nav rows at :1871, :1993, :2055; its row builders at :767, :821, :1254, :2256, :2313 set doc_id = kb, the rows inserted at :498 were not traced. service/nav/nav_service_router.go has no InsertChunks/UpdateChunks/DeleteChunks call (grep).
- Prod parity: /home/jo/rf/ragflow_p1/rag/advanced_rag/knowlege_compile/dataset_nav.py:492 sets doc_id = kb_id (read by Codex).
- Globals: forkmode.Set returns restore (forkmode.go:57), engine.InstallForIntegration returns restore (qdrant_integration.go:49), both wrapped in t.Cleanup in every file; B4 saves and restores kcWiringDeps (task pin :261-262); InitKnowledgeCompilerDeps writes only kcWiringDeps (knowledge_compiler_wiring.go:85-89). NewQdrantEngineForIntegration refuses any non-private or loopback endpoint and any port other than 6333 (qdrant_integration.go:27-35) and runs before the first raw HTTP call in every file; run id is regex-checked; collections are 404-checked before use and dropped in cleanup; the runner sets a fresh U7IT_RUN per package (implementer brief :30), so the shared tenant collection name does not collide across packages.
- Mutant patches (14, read): each inserts `return v.r.<Verb>(...)` as the first statement of the named compileStoreView method, or swaps the named handle at datasetnav.go:168, service.go:467/:778, knowledge_compiler_wiring.go:87-88, as the cell table says. mutants.tsv records every listed cell failing (extra kills: kc-view-search also fails A28 and A37).

## Findings
F1
- UNIT: A54c (TestRC650X1BA54c_SplitReplacesTheCompiledCluster)
- VERDICT: MINOR
- REASON: the split-row check reads title_kwd, parent_kwd, type_kwd but not doc_id; a change writing a non-empty wrong doc_id (e.g. the cluster name) still passes, although prod writes kb_id and RC-717 is about this field.
- EVIDENCE: internal/service/nlp/rc650_x1b_qdrant_integration_test.go:324; prod dataset_nav.py:492; Qdrant insert needs only a non-empty doc_id (internal/engine/qdrant/chunkstore.go:349-353). VERIFIED.
- SCOPE: that test file only: add `|| row["doc_id"] != kb` at :324.

F2
- UNIT: A54a, A54b, B4, D7, D11, A2, A25, A30, A36, A37
- VERDICT: NIT
- REASON: no read-back that C landed in the compile collection before the action (A12 :304 and A28 :420 have one); assertGone would pass vacuously if a plant were silently skipped, RC-717's own failure class. Not vacuous today: every plant carries doc_id and each delete cell's mutant kill implies the row was found.
- EVIDENCE: plantC in each file (e.g. nlp :170-185) returns after InsertChunks without a read-back. VERIFIED.
- SCOPE: the five new test files only (plantC helper).

## Verified clean
- RC-717 line (datasetnav.go:1509) matches the create path (:1115) and prod.
- Each pin follows its cell: plant C through the router before the profile row (A28 via WriteMergedStructure on the router, A16/P1.6 plant nothing in compile by design), decoy S with the same id (A2 and A16: same doc_id, different id, as the table allows for document-keyed reads), and a distinguishing assertion (B1 vs B2 content, variant V1 vs V2, decoy payload DeepEqual before/after).
- A30: the table names `knowledge_graph_kwd=entity`, the pin plants `type_kwd=entity`; on Qdrant the `knowledge_graph_kwd` filter matches either field (internal/engine/qdrant/chunkstore_filter.go:103-105), so the ghost scan (writer.go:1053-1066) finds G and the delete is the one at :1101; no kg_build_meta marker is planted, so the marker delete (:1147) does not run. Table wording loose, pin correct.
- Build tag `//go:build integration` on line 1 of all five files.
- A54b plants no nav_doc row (Terra r1 F1 on the plan honoured); A37 uses WithArtifactVersion(ctx, 1) and a non-wiki row type; B4 binds through InitKnowledgeCompilerDeps.

## Tests touched
Five new integration-tagged files; no existing test changed.

## Verdict
SHIP WITH FIXES (F1; F2 optional).
