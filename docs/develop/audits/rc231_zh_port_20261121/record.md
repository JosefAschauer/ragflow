# RC-231 lab zh port, RC-240 lab fix (2026-11-21)

Branch `lab/rc231-zh-port`, worktree `/home/jo/rf/ragflow_go-rc231`.

## Change

- **zh values from prod** `ef9e210d8` (`web/src/locales/zh.ts`, verbatim):
  - the 58 fork-form keys;
  - the 4 `knowledgeDetails.artifactGrouping*` keys;
  - the 15 `knowledgeConfiguration.parserLabel.*` keys.
  - The sorted added lines equal prod's, except prod's `knowledgeDetails.artifactGrouping` label. Lab en has no such
    key and no lab source uses it, so a zh value would be a dead key.
- **zh values written by the lab** (no prod counterpart; sol r1 F1 and F5):
  - `forkRunRefusal{Parser,Raptor,ArtifactHeadingPrefix,VisualGraph,LlmExtras,ParentChunks}`;
  - `forkUnavailable{Generate,VisualGraphBuild,TagMethod}`;
  - `forkParserSettings{ChangeWarning,AppliedSkipped}`;
  - `knowledgeDetails.applyVisionRagSettings`.
- **`parsing-card.tsx`:** `t('processDuration')` becomes `t('knowledgeDetails.processDuration')`, the same as prod.
  The bug is latent: `PopoverContent` is exported but never rendered.
- **RC-240** (sol r1 F3, prod + lab, pre-existing): the 4 `graphRagEffectiveLimits*` strings used single-brace
  placeholders, which i18next renders literally (`config.ts` sets only `escapeValue`). They now use `{{ }}` in en
  and zh.
- **Test** `setting/fork-profile/__tests__/locale-keys.test.ts`:
  - The `ZH_UNTRANSLATED` ratchet is removed in favour of "every key resolves in zh".
  - The scan also collects full-key literals (`knowledgeConfiguration.…`, `knowledgeDetails.…`) in any quote style,
    except a React `key:`. Keys are accepted in back quotes as well (sol r2 #1).
  - `EXTRA_FILES` adds `parsing-card.tsx`, `apply-parser-config-dialog.tsx` and `reparse-dialog.tsx`.
  - Chunk-method labels: `ForkChunkMethods` and the template are read from `chunk-methods.ts`, and every label must be
    non-empty in en and zh.
  - RC-240 pin: a real i18next instance interpolates the 4 keys with the component's option names; no brace may
    remain.

## Verification

- Suite: 75/75.
- Full web Jest: 231 suites, 1802 tests.
- tsc: 61, the baseline; none in touched files.
- oxfmt: clean.
- Mutants killed:
  - the prefix revert;
  - an empty zh `parserLabel`;
  - deleting zh `tocExtraction`, a prop-literal key, a map-literal key, an extra-file key and a backtick key;
  - a restored single brace;
  - a misspelled chunk-method template.

## Review (sol, 2 rounds)

- **r1: SHIP WITH FIXES.**
  - F1: the lab-only keys and the scan gap. Applied.
  - F2: weak parserLabel parity. Applied.
  - F3: the single-brace placeholders. Filed as RC-240; lab fixed here.
  - F4: `runningStatusQUEUED` in the unrendered popover. Latent; register.
  - F5: `applyVisionRagSettings`. Applied.
- **r2: SHIP WITH FIXES.** #1, the backtick gap, applied.
  - Remaining, pre-existing: the RC-240 option names are typed into the test rather than read from the component.
  - Remaining, pre-existing: `resolvesIn` accepts an object node.
  - Remaining, cosmetic: the fork dialogs say 解析器设置 where siblings say 解析设置.
