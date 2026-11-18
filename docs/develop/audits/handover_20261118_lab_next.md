# Lab handover 2026-11-18 → next lab session

Read this file, then the top two ledger entries of `docs/develop/go_migration_execution.md`. The standing rules are
in `.claude/CLAUDE.md`, `AGENTS.md` and the memory index (new: `feedback_lab_test_triage_compare_prod.md`,
`reference_lab_web_jest.md`). This session is the only writer of the production bug register. The prod session is
"Ragflow Prod fixes"; it was sent RC-201, RC-205, RC-207 and RC-208 as information.

## State

- Branch `spike/go-qdrant-rc1`, head after `aadaa9ced`.
- Deployed: the ingestor was recreated on binary `2d963c73…` with config md5 `c758612c…`, so all three app
  containers run unit 7b. Unit 7 P1 is closed and the throwaway dataset `6c2e070e…` is deleted.
- Merged, **not deployed** (the lab web image has not been rebuilt):
  - RC-191 (`2abf7a4ef`): Escape counts as No in the apply-parser-settings dialog.
  - RC-192 (`e4a03174b`, `284c07a14`): the web Jest suite is green, 217/217 suites and 1606 tests.
    - Unit B changes runtime behaviour: `preprocessLaTeX` is back to the fork behaviour, so formulas ending in a
      letter or a command convert again.
    - Unit C deliberately does **not** restore ragflow_p1's DOMPurify string pass (rebase prompt L68). The restore
      stays on branch `lab/rc192-c-dompurify` (`99a820c82`) in case the operator overrules.
- Web Jest needs a borrowed `node_modules`; see `reference_lab_web_jest.md`. Remove the symlink afterwards. The
  RC-192 worktrees are removed.

## Next

1. **Lab web rebuild and deploy** for RC-191 and unit B. First find out how the lab serves the web (compose files
   under `docker/`, the rf-chat-go renderer memory, `docker/README.go-lab-build.md`). The operator's OK covers lab
   rebuilds the ledger requires. Afterwards: smoke the settings dialog (Escape) and one chat answer with inline math.
2. **RC-206:** port ragflow_p1's `web/jest-esbuild-transformer.cjs`, which uses babel only for files with
   `jest.mock(`. Then try replacing unit A's `@/components/markdown-editor` mock in
   `parser-config-validation.test.ts` with a `mermaid` mock. The full Jest suite must stay green.
3. **Open register items from this session**, each needing design and review:
   - RC-201 (inner LaTeX de-escape; keep a bare `\\` as a row break);
   - RC-203 (`htm`/`html` source-locate asymmetry; upstream);
   - RC-204 (Switch `useId` vs `FormLabel htmlFor`; upstream);
   - RC-207 (the allow-list keeps any className; prod and lab);
   - RC-208 (`data:` images in HighLightMarkdown).
   - RC-205 is the prod session's to decide; the fix steps are in the entry.
4. Later, unchanged: per-field lexical indexing for upstream datasets; the text-to-SQL and GraphRAG units; WP17 at
   the next upstream GA tag. Mythos: nothing before 2026-11-21.
