# RC-650 X6 brief + gate review, Terra r1

- Reviewer: codex gpt-6.1-terra (profile: default), plus a lead-agent check of each finding against the code
- Model: gpt-6.1-terra, effort high (Codex 0.177.4, `-s read-only`)
- Scope: `docs/develop/audits/rc650_x6_implementer_brief.md` and `docs/develop/audits/scripted_steps_20261212/x6_gate.sh` (commit dface55a5); code read in `/home/jo/rf/ragflow_go-rc650x6` at 3fe6c9f38e
- HEAD: main checkout dface55a5cbdc7e74a25a48f2fe838f82e8ddeb8 (= 3fe6c9f38e + the brief/gate commit)
- No tests or containers were run. Codex left the tree unmodified (`git status --short` unchanged).

## Impact checked

Tools: CodeGraph `callers`/`impact` in the X6 worktree, plus Serena `find_referencing_symbols` for the callback registration (Codex). The reviewer agent checked the remaining items with grep and read.

- `compileDirtyWikiDocument` (knowledge_compiler_wiring.go:198): registered at :95 (`SetWikiDirtyCompiler`); exercised directly by knowledge_compiler_wiki_reconcile_test.go:216. No existing dirty-compile test calls `forkmode.Set` (grep), so with D1's `forkprofile.Of` and fork mode off there is no DB read and the existing tests keep their path.
- `resolveWikiTemplateIDs` (:333): one caller, the dirty compiler at :226.
- `wikiActiveStates` (pipeline_executor.go:1173): callers pipeline_executor.go:516, fork_compile_run.go:145, knowledge_compiler_wiring.go:272, pipeline_executor_test.go:115. Adding an optional key read breaks none of them.
- `wikiActiveStateValues` (component.go:311): caller component.go:299, test component_test.go:41, which checks `payload` only and not an exact key set.
- `WikiMapActiveState` (common/deps.go:208): the production literals at wiki_incremental_state.go:125 and pipeline_executor.go:1178 are keyed. Every test that builds one (component_test, wiki_map_cache_test, rc649_dirty_owner_test, knowledge_compiler_wiki_reconcile_test, wiki_products_vectorless_test, knowledge_compile tests) uses keyed literals, so a new field breaks none.
- `runVersionedMap` (wiki_map_cache.go:40; read at :51-61) and `buildActiveMapState` (wiki_incremental_state.go:116-131): exercised by the existing wiki MAP-cache tests through `runMap`/`run`.
- `ChunkService.RemoveChunks` (chunk.go:1810): reached from the chunk handler and from the remove, permission and SDK-contract tests. The existing stats-error test checks the count and the error and does not forbid a mark.
- ALLOW (x6_gate.sh:36-43): covers every production site that D1-D8 prescribe. No missing file was found. KEEP lines (x6_gate.sh:45-49) each occur once at base: chunk.go:1901, chunk.go:1445, knowledge_compiler_wiring.go:95.

## Findings

### F1
- UNIT: brief cell X6P7f (brief:303); step 2 (brief:339)
- VERDICT: should-fix (Codex said must-fix; downgraded because step 2's "a cell outside that set passes on base" guard catches it, at the cost of a STOP cycle)
- REASON: X6P7f asserts "L is free while the seam runs" and "the happy path completes". It does not assert that the seam ran or that a compiled insert happened. On base, a fork document with no ParserConfig binding takes the full delete (knowledge_compiler_wiring.go:222-232) and returns nil without calling the seam, so the assertion is vacuous and the cell can be GREEN on base.
- EVIDENCE: brief:303; knowledge_compiler_wiring.go:222-232
- SCOPE: brief X6P7f assertion text: add "seam called exactly once; the compiled page inserted; publish once".
- VERIFIED

### F2
- UNIT: brief cell X6P9(a) (brief:305); mutant `tk-no-window-deadline` (brief:370; gate:64)
- VERDICT: must-fix
- REASON: In X6P9(a) the compile-store insert "waits for ctx done". Under the no-deadline mutant, `wctx` derives only from the live lease ctx, so the insert blocks until the `go test` timeout. The resulting panic prints no `--- FAIL: TestRC650X6P9_` line, so the gate's FAIL extraction (gate:203) finds nothing. The mutant is reported INVALID or PARTIAL instead of KILLED, and the panic also aborts the other cells in that run (for example X6P7e in `tk-window-parent-ctx`).
- EVIDENCE: brief:305, brief:370, x6_gate.sh:64, x6_gate.sh:203-208
- SCOPE: brief X6P9 fixture: the insert double waits on `ctx.Done()` or a test-owned bound (for example 2 s), and on the bound it calls `t.Errorf` and returns an error. The same bound applies to the X6P8 blocking publisher.
- VERIFIED (control flow read; not run)

### F3
- UNIT: brief cell X6P1q (brief:322)
- VERDICT: should-fix
- REASON: "wiki rows whose `source_chunk_ids` exclude the switched chunk" is also satisfied by rows with empty `source_chunk_ids`. The second run's "nil" does not show that the base compare ran with equal hashes, because a path that skips the compare also returns nil.
- EVIDENCE: brief:322; rc650_fix_design_20261213.md §X6 (~:507)
- SCOPE: X6P1q assertions: the rows name at least one of the two retained chunk ids and none of the switched one. On the second run, assert that the compiled path ran (a seam-free real run that writes), or record that the base-equal case is pinned only by the unit cells.
- VERIFIED

### F4
- UNIT: gate `unit_run` / `qd_run` callers (x6_gate.sh:160, :169, :187)
- VERDICT: note
- REASON: The runner's exit status is discarded and success comes from the log text (package `ok` line, PASS names, no FAIL). A runner that prints the expected lines and then exits nonzero is accepted. `pins_check` requires the package `ok` line, so in practice the risk is low. The brief forbids the implementer from editing the gate, so this is the lead's to fix if wanted.
- EVIDENCE: x6_gate.sh:79-91, :160, :169, :187
- SCOPE: gate only (lead)
- VERIFIED

### F5 (lead-agent check)
- UNIT: brief D2 (brief:162-166)
- VERDICT: should-fix
- REASON: D2 says to extract `wikiTemplateIDs` from `resolveWikiTemplateIDs` :351-366 and also to "keep prod's order of the binding in the compile loop". The extracted code returns ids in the order of `Find(&templates)` with `id IN ?` and no ORDER BY (database order), followed by `DeduplicateTrimmed`. It does not return them in input order. The implementer must choose between reordering inside the helper, which changes the non-fork path that D3 says stays unchanged, and reordering only on the fork path. Either choice is untested.
- EVIDENCE: knowledge_compiler_wiring.go:349-366
- SCOPE: brief D2: state that the helper keeps today's order and the fork path re-filters the binding's ids in binding order (or say that order is not significant and drop the sentence).
- VERIFIED

### F6 (lead-agent check)
- UNIT: brief cell X6P11c(a) (brief:317); mutant `kw-base-after-compile`
- VERDICT: should-fix
- REASON: The mutant hashes `p.nextActiveState`'s encoding instead of the read payload. If the stored payload P is what the pipeline itself would encode for the cell's inputs (an unchanged recompile), then `json.Marshal(nextActiveState)` equals P byte for byte (wiki_incremental_state.go:120-124), and the mutant survives.
- EVIDENCE: wiki_incremental_state.go:116-131; wiki_map_cache.go:51-61
- SCOPE: brief X6P11c(a) setup: P must differ from the state the run produces (for example a stored state with an extra or stale chunk, or non-canonical JSON whitespace).
- VERIFIED (code read); survival is SUSPECTED, depending on the fixture chosen

### F7 (lead-agent check)
- UNIT: brief cell X6P7e (brief:302)
- VERDICT: note
- REASON: "cancelled during the re-load" is observed only if the source-engine double returns `ctx.Err()` on a cancelled ctx. The fixture section (brief:285) does not say so, and without it a correct implementation can fail the cell. The cell also needs the window `Search` to be distinguishable from the snapshot `Search` (for example by call count).
- EVIDENCE: brief:285, brief:302
- SCOPE: brief fixture text
- VERIFIED

### F8 (lead-agent check; citation drift)
- UNIT: brief hard facts
- VERDICT: note
- REASON: The stats return is chunk.go:1866-1868 (`:1865` is `if deletedCount > 0`). The brief cites :1865-1867 here and in D8. The x1b raw-HTTP fixture is `x1bSetup` at rc650_x1b_qdrant_integration_test.go:48; the type `x1bEnv` is at :37. `exclusiveLocks`/`hookLock` live in `forkrun` test files and cannot be imported from `task`, so they have to be copied (the brief says "patterns"). All other checked citations match (:95, :198, :212-282, :284, :333, :369, :428, :467, :707, chunk.go:122/1445/1810/1860/1884-1887/1901/2325/2574, stub.go:36-38, knowledge_compiler_wiki_reconcile_test.go:118 and :37-45, x5 fixture :42, compile_sites_test.go:290, forkmode.go:57).
- EVIDENCE: chunk.go:1865-1868; rc650_x1b_qdrant_integration_test.go:37, :48
- SCOPE: brief text
- VERIFIED

## Answers

1. Hard facts: they match except the drift in F8. D5, D6, D7 and D8 match the code they rely on.
2. D1-D9: D2's order is an open implementer choice (F5). D5 (snapshot before the branch decision; the digest fields), D6 (the document re-read before the digest, the MAP compare under L, then the write), D7 (hash of the raw payload read at :51-61 before unmarshal, `""` when absent, key `base_sha256`) and D8 (`!ee` stub, so only the stats branch can be pinned) contradict neither spec nor code.
3. Cells: X6P7f can be GREEN on base (F1). `tk-no-window-deadline` can hang instead of failing X6P9 by name (F2). `kw-base-after-compile` may survive, depending on the fixture (F6). The other pairs were checked by reading only. `tk-fork-legacy-loader` against X6P1 and `tq-write-on-source` against X6P2q are killed by construction (the compile-store view routes to the compile collection, engine/compile_store.go:19-49). The base GREEN set X6P3/X6P14/X1P2/X6P2q is consistent with the base code; nothing was run.
4. Gate: the ALLOW list is complete and the KEEP lines occur once each. The cell regex `${P}${id}_[A-Za-z0-9_]*` and the FAIL extraction `${P}[A-Za-z0-9]*_` handle X6P7b, X6P1q and X1P2 correctly (the extraction stops at the first `_`). The qdrant tier uses the private address with a sweep trap. Exit status is ignored (F4).
5. Existing tests outside ALLOW: none found that breaks (see Impact checked).

Verdict: SHIP WITH CHANGES (F2 must-fix; F1, F3, F5, F6 should-fix; F4, F7, F8 notes). Codex's own verdict line was DO NOT SHIP, driven by F1 and F2. F1 was downgraded because step 2 already guards it.
