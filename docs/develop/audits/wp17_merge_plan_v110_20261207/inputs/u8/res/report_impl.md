# U8 implementation report (implementer hand-back, saved by the lead 2026-12-10)

The harness refused the implementer's own Write of this file ("Subagents should return findings as text"), so the
lead saved the hand-back here. Counts and per-run evidence are in `summary.txt` and the files it names.

## Outcome

- Commit `8bd929e686` on `lab/u8-timeline` (worktree `/home/jo/rf/ragflow_go-u8`, base `ae93721420`); 85 files.
- Every check the brief lists is green, every mutant turned its pin red, and no stop condition was hit.
- Not pushed, deployed or merged.
- Lead check: `git diff ae93721420 8bd929e686` is empty over the six Go stub files, `web/src/ee-stub` and
  `vision_sidecar`.

## Impact checked

- **Codegraph callers:**
  - Run for `KindToVariant`, `KindToTaskType`, `validateAndCorrectChain`, `normalizeTaskType`,
    `normalizeCompilationKind`, `compilationStatusEntryMatches`, `resolveDatasetStructureKind`,
    `loadBuiltinTemplates`, `productsToChunkDocs` and `structure.Run`.
  - `impact` on `KindToVariant` finds 44 symbols; on `KindToTaskType`, 19. The output is in `impact.txt`.
  - Production callers of `KindToVariant`: `structure.Run`, `compiledVariants`, `loadBuiltinTemplates` and
    `KwdToVariant`.
  - Production callers of `KindToTaskType`: `compiledTaskTypes`, `recoverDocTypesFrom` and
    `documentKnowledgeCompileTypes`.
  - Each caller gains only the `timeline` arm it had at `18a0b0b4f^`.
  - Lead amendment (diff review sol r1 F4, 2026-12-10): the `KindToVariant` list is incomplete. At `8bd929e686`,
    `codegraph callers KindToVariant` also finds `recoverDocTypesFrom` (`consumer.go:491`),
    `documentKnowledgeCompileTypes` (`knowledge_compile_status.go:80`) and `Invoke` (`component.go:163`). The
    reviewer and Codex read all three and found no defect.
- **Serena was not available to the implementer.** It ran `git grep` for non-call uses of every touched symbol
  instead. The only hit is a string inside a `t.Fatalf` message, so no symbol is used as a callback or method value.
- **Seam reads:** 11 call sites, plus the kept `additionalBuiltinTemplates` call (design §1).
- **No new guard.** RC-644's engine gate is unchanged.

## Changes

- **Go lab files:** G1-G5 (`common/kinds_lab.go`, `structure/timeline_lab.go`, `knowledge_compile/dataset_log_lab.go`,
  `service/dataset/compilation_kinds_lab.go`, `service/datasetartifact/structure_kinds_lab.go`).
- **Swaps:** the 11 one-identifier swaps at `types.go:331,355`, `chain.go:309`, `structure.go:281,290`,
  `dataset_log.go:41,45,130`, `compilation_status.go:136,156` and `structure_graph.go:717`.
- **Restored helper:** `dropIsolatedTimelineEntities` is verbatim from `18a0b0b4f^` and needed no change to compile.
- **Test ruling (§3):** exactly the four edits it lists.
- **Pins:** P1-P8 in seven new `*_lab_test.go` files. The two restored tests are in `structure/timeline_lab_test.go`.
- **Web W1-W8:**
  - The three `timeline-x6-graph` files are taken from `998096ce38^`.
  - The other hunks were applied by hand onto HEAD's `Base*` plus `...Private*` shape.
  - 16 locale lines are restored.
  - W pin: `web/src/components/structure-graph/__tests__/timeline-kind.test.tsx`.
  - W3 trace-kind case: in `web/src/hooks/__tests__/use-dataset-generate-status.test.tsx`.
- **Rebase prompt:** a "D7 Timeline compile kind (U8)" bullet after DingTalk, and a Timeline seams bullet.

## Pin × mutant

M01-M16 and WM1-WM7 are all red. The lists are in `summary.txt`; the logs are `mut_M*.txt` and `wmut_WM*.txt`.

- **P7:** stays green under M01. The converter reads `kindOrVariant` and `CanonicalCompilationKind`, not
  `KindToVariant`. Its killing mutant is M16, which folds timeline into graph in `CanonicalCompilationKind`, so P7
  guards the kind → `compile_kwd` mapping.

## L-sections naming changed files (`l_sections.txt`)

- Only L108 ("Upstream v1.1.0 merge decisions"), at U8's own bullets.
- An L66 hit (line 4202) is a false positive: it names `internal/entity/models/types.go`.

## Deviations

1. **P1 first draft:** a redundant `||` failed vet in the test build. It was simplified (one fix cycle).
2. **W pin renderer:** it first used `CompilationTemplateKind.Timeline`, which left WM2 green, because in jest both
   sides become `undefined`. It now uses the literal `'timeline'`, and WM2 is red.
3. **oxfmt reformat:** oxfmt reformatted `timeline-kind.test.tsx` after the first web-mutant round and after the full
   jest run.
   - Re-run on the committed pins: the narrow jest, all web mutants and tsc.
   - Not re-run: the full jest, because the change was formatting only.
4. **Raw logs:** they were filtered to RUN/PASS/FAIL/ok lines (about 0.4 MB of evidence). The raw logs were not
   committed.
5. **No `locales` test:** `src/locales` holds no test file. The `en` keys are pinned in the W pin.
6. **CLAUDE.md:** `.claude/CLAUDE.md` is not tracked in the worktree, so the main checkout's copy was used.
7. **Brief wording:** "seven stub files" is six files holding seven stub symbols.

## Open risks

- **RC-644 (pre-existing):** a timeline compile cannot complete on qdrant, and the X6 view cannot render in the lab.
  Both are covered by unit pins only.
- **`ee` build:** `TaskTypeTimeline` may collide with an enterprise constant. This is noted in L108.
- **Later upstream:** `d6b645987f` (legend and full-screen) touched other structure-graph files. The Timeline case is
  restored as it was at `998096ce38^`, without those features.
