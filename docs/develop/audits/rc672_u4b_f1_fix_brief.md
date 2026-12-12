# RC-672 U4b fix round 1 (F1): implementer brief

Source of the finding: `audits/rc672_u4b_diff_review_r1.md` F1 (Codex gpt-6.2-sol, round 1, APPROVE-WITH-FIXES). Every
other unit of U4b passed, so do not redo or change it.

## Hard facts (verified by the lead, 2026-12-12)

- **Worktree:** `/home/jo/rf/ragflow_go-rc649`, branch `rc672/u4b`, HEAD `497351a772` (the U4b commit), clean apart
  from the untracked `.codegraph/` and `.serena/`. The worktree has its own CodeGraph index: use the `codegraph` CLI
  first (impact, callers), and Serena `find_referencing_symbols` for method values. Use grep only for literals. The
  md5 of `.serena/project.yml` is `56e15ee7985e21f78940983d68935e8f`; restore it before committing if it changes.
- **Gate:** `S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212; bash $S/u4b_gate.sh go|qdrant|mutants`.
  - Env defaults: `WT` = the worktree; `EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc672u4b-evidence`;
    `MUT=$EV/mutants`. Go tests run only through the gate or build.sh, never raw `go test`.
  - Logs contain NUL bytes: use `grep -a`.
- **The defect:** `processBatch` (`internal/ingestion/knowledge_compile/consumer.go`).
  - `completedDocsWithoutNavInput(completed, navIn)` (`:1319`, called at `:958`) puts every completed document that
    has no nav input into `removeNavLocked`.
  - A completion whose Variants are exactly `["wiki"]` has no tree or pageindex products selected
    (`productsForVariants`, `:931`), so it always lands there.
  - Before U4b, a batch whose completions were all wiki-only and unchanged returned early at `:810`. U4b adds
    `len(replaced)==0` to that early return, so the following batch now continues and removes `e`'s nav:
    `[D(d), C[wiki](d), C[wiki](e)]`, where `e` has a nav entry and the wiki contributions are unchanged. This is a
    regression of U4b.
- **Emitters of `Variants == ["wiki"]`** (lead enumeration):
  - `internal/ingestion/task/knowledge_compiler_wiring.go:456`, the dirty Wiki replace. It republishes the wiki
    variant only and leaves the document's tree rows (and nav) live.
  - The pipeline completion, `pipeline_executor.go:537` `mergeCompiledVariants(old, current)`. This yields `["wiki"]`
    only when the document's previous and current compiled variants are both wiki-only, that is, when it has no
    tree or pageindex products and so no nav entry. A tree→wiki template switch publishes `[tree, wiki]`.
  - So a wiki-only completion of a document that is **not** in `replaced` must never remove nav.
- **Must stay true:**
  - A replaced document (its batch has a `doc_deleted` and its last event is a completion) whose trailing run is
    wiki-only still loses its nav. This is U1 case #4 and matches the two-batch outcome.
  - `TestProcessBatchRemovesNavigationForGraphOnlyDocument` (`nav_lifecycle_test.go:169`) still passes. A graph-only
    completion still removes nav.

## Steps (stop at the first failure and report it in the fixed shape)

| # | Step | Failure state |
|---|------|---------------|
| 1 | Impact: `codegraph impact completedDocsWithoutNavInput` and `callers removeNavLocked`. Record the results. | report the miss |
| 2 | Write a unit-tier pin `TestRC672U4WikiOnlyBystanderKeepsNav`, in `rc672_u4b_test.go` or next to the nav lifecycle tests. Use whichever harness already observes `removeNavLocked` and nav upserts. Batch: `[D(d), C[wiki](d), C[wiki](e)]`, where `e` and `d` have nav before the batch and `e`'s wiki contribution is unchanged. Assert that `e` keeps its nav and that `d`'s nav is removed. Add a second case, a lone `[C[wiki](e)]` whose wiki diff HAS affected keys: assert that `e` keeps its nav. | — |
| 3 | Prove the pin with a temporary checkout of the old consumer. First case GREEN on `82c1d8dbfe`'s `consumer.go`, RED on `497351a772`. Second case: record GREEN or RED on both; it is pre-existing if RED on base. Restore. If the first case is not RED on HEAD, STOP: F1 is refuted. | STOP + report |
| 4 | Fix: in the nav-removal selection, skip any completed entry whose Variants are exactly `["wiki"]` unless its doc is in `replaced`. Use the smallest form, for example pass the `replaced` set into `completedDocsWithoutNavInput`. Update its comment. Touch nothing else. | — |
| 5 | Add the pin's name to `GO_PINS` in `u4b_gate.sh` and to `rc672u4b_anchors.txt` (same format as the existing lines). | — |
| 6 | Mutant `go-wiki-bystander-nav-removed`: revert the exemption. Write it to `$MUT/` as the U4b brief did (edit, `git diff > $MUT/<id>.patch`, `git checkout -- <file>`). Then check that every existing patch in `$MUT` still applies with `git apply --check`. Regenerate any that no longer apply, with the same intent. | report which ones were regenerated |
| 7 | Run `u4b_gate.sh go`, then `qdrant`, then `mutants`. All must pass: 25/25 Qdrant PASS, 0 SKIP; every mutant KILLED. | STOP + report |
| 8 | Commit on `rc672/u4b`: `fix(knowledge_compile): RC-672 keep the nav of a wiki-only completion that is not replaced (U4b r1 F1)`. Include the attribution lines from your system reminder. Stage only the Go files you changed. Do not stage `.serena` or `.codegraph`. | — |

## Report

Give the commit SHA, the step 3 RED/GREEN table, the gate tails (`ok` lines), the mutant table, and every brief
challenge. Report each failure as UNIT, VERDICT, REASON, EVIDENCE, SCOPE.
