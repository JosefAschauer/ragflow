# W1 web code review r1 (sol)

Reviewer: codex gpt-6.1-sol (profile: default). Scope: `git diff c350788a3 365945ca8 -- web/` in /home/jo/rf/ragflow_go-u7w. Findings verified against source by the invoking reviewer agent.

## Impact checked
CodeGraph CLI impact/callers (JSX consumers missed by CodeGraph, covered by grep; Serena unavailable for TS):
- useUpdateKnowledge: dataset/setting/hooks.ts:84 (upstream settings save), use-rename-dataset.ts:14 (upstream branch). No other production caller.
- useUpdateForkKnowledge: fork-profile/saving-button.tsx, use-rename-dataset.ts:15 (fork branch).
- useRenameDataset: datasets list and home cards (both pass the full IDataset row, fork_profile preserved).
- useSaveDatasetOfKind / DatasetKindCreatingDialog: datasets/index.tsx.
- DatasetCreatingDialog (restored upstream file): wrapper has no callers; exported InputForm used as the upstream choice.
- SavingButton: fork settings page.

## Answers
1. Wire: fork create sends the fork form values as-is, upstream sends upstream's form body; `dataset_kind` only in `params` (use-save-dataset-of-kind.ts createDatasetOfKind). Rename dispatches on `dataset.fork_profile`; no cross-kind path found. PASS.
2. `git diff --quiet db1cd5929 365945ca8 -- dataset-creating-dialog.tsx use-knowledge-request.ts` exit 0: byte-identical. No remaining caller relying on old fork semantics. PASS.
3. See F3/F4. i18n: see F2.
4. See F1. Fork preselected matches W1c pin: not a defect.

## Findings

UNIT: W1 create dialog | VERDICT: FIX (Medium) | REASON: switching kind remounts a different form; the typed name and selections are lost (both directions). | EVIDENCE: web/src/pages/dataset/setting/fork-profile/dataset-kind-creating-dialog.tsx:83-87 (conditional `key="fork"`/`key="upstream"` forms) | SCOPE: dataset-kind-creating-dialog.tsx (lift the name draft into the dialog and seed the mounted form's default; upstream file stays untouched). Acceptable to defer if the design accepts it, but record it.

UNIT: W1 i18n | VERDICT: FIX (Medium) | REASON: three new keys exist only in en.ts; `fallbackLng` is DEFAULT_LANGUAGE_CODE (config.ts:53,90), so a `VITE_DEFAULT_LANGUAGE_CODE=zh` deployment renders raw keys (Codex executed i18next: `knowledgeList.datasetKindFork`). | EVIDENCE: web/src/locales/en.ts:402; web/src/locales/config.ts:53,90; web/AGENTS.md:83 names zh.ts + en.ts as the common pair | SCOPE: add the keys to zh.ts (no blanket propagation needed).

UNIT: W1 hooks layering | VERDICT: FIX (Low, convention) | REASON: hook file imports `@/utils/api` and `@/utils/request` directly, which web/AGENTS.md "Network Request Layering" forbids. | EVIDENCE: web/src/pages/dataset/setting/fork-profile/use-save-dataset-of-kind.ts:6-7,20-25; web/AGENTS.md:134 | SCOPE: move createDatasetOfKind into a fork service module (not knowledge-service.ts if it must stay upstream-identical).

UNIT: W1 query keys | VERDICT: NOTE (Low, convention) | REASON: new hooks write raw queryKey arrays; web/AGENTS.md:95 mandates a factory. The readers are upstream's raw keys (`[KnowledgeApiAction.FetchKnowledgeList]`, `['fetchKnowledgeDetail']`), so the prefixes currently match and there is no stale-cache defect; a fork-local factory would only alias upstream literals. Justified as mirroring upstream readers; leave or add a small fork factory. | EVIDENCE: use-save-dataset-of-kind.ts:50; use-update-fork-knowledge.ts:40,43 | SCOPE: the two fork hook files only.

## Tests
Codex could not run jest (EROFS on /tmp cache); targeted lint passed; tsc errors only outside changed files. Implementer's 192/192 stands unreproduced by this review.

## Verdict
SHIP WITH FIXES (F1, F2; F3/F4 convention-level).
