# RC-206 — lab Jest transformer port (2026-11-18)

Change: `web/jest-esbuild-transformer.cjs` is ragflow_p1's transformer (`HEAD:web/jest-esbuild-transformer.cjs`,
fork `bab0de076`): babel (jest-hoist + preset-typescript + modules-commonjs) runs only for files containing
`jest.mock(`, then esbuild for every file. The lab's old version sent every file containing `ock(` through
esbuild-jest's babel path, which has no TypeScript preset.

Node modules: `/home/jo/rf/ragflow-go-lab/web/deps-875ab8b8/node_modules` (lockfile md5 `875ab8b8…`), linked as
`web/node_modules` for the runs and removed afterwards.

| File | Command | Result |
|---|---|---|
| `unitA_new_transformer_mermaid_mock.txt` | `npx jest src/components/pipeline-operator-tabs/parser-config-validation.test.ts` (new transformer, `mermaid` mock instead of the `@/components/markdown-editor` mock) | 3/3 pass |
| `mutation_old_transformer_unitA.txt` | same test, `--no-cache`, HEAD's old transformer restored temporarily | fails: `floating-selection-toolbar.tsx: Cannot transform the imported binding "HeadingTagType"` (the RC-206 defect) |
| `probe_new_transformer.txt` / `probe_old_transformer.txt` | throwaway `src/rc206-probe.test.tsx` (below), `--no-cache`, new vs old transformer | new: 1/1 pass; old: `Cannot transform the imported binding "QueryClient"` |
| `jest_full_final.txt` | `npx jest --no-cache` on the final tree | 217/217 suites, 1606/1606 tests |

The probe shows that the "imported bindings must not appear in type annotations" and "`.tsx` loads with the plain
`ts` loader" rationales in lab test comments no longer hold; those comments were removed (code unchanged). The
jest-hoist `mock`-prefix rule still holds and stays documented.

Probe source (deleted after the run):

```tsx
import { render } from '@testing-library/react';
import type { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const client: QueryClient = new QueryClient();

function Wrapper({ children }: { children?: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

it('compiles imported types in annotations and JSX under jest.mock', () => {
  const { getByText } = render(
    <Wrapper>
      <span>ok</span>
    </Wrapper>,
  );
  expect(getByText('ok')).toBeTruthy();
});
```

Checks: `npx oxfmt --check` on every changed file exit 0; `npx oxlint` on them exit 0 (two unused-parameter warnings
on the transformer's `process(content, filename, config, opts)` signature, as in ragflow_p1).

Review: `review_sol.md` (codex gpt-6.1-sol, SHIP WITH FIXES). F1, a stale comment in
`src/components/model-tree-select.test.tsx`, is fixed; that suite passes 3/3 (`model_tree_select_after_f1.txt`).
F2–F4 are known gaps. They are latent, because no current file has these shapes, and ragflow_p1 has the same code:
- F2: `.ts` with JSX and `jest.mock(` fails in babel (`isTSX` is false for `.ts`), while the old path accepted it.
  `tsc` rejects JSX in `.ts` anyway.
- F3: the trigger is `jest.mock(` only, so a file whose only hoisted call is `jest.unmock`/`deepUnmock`, or that
  aliases `jest`, is no longer hoisted.
- F4: preset-typescript drops a bare class field (`field;`) in `jest.mock` files, although
  `useDefineForClassFields` is true, and it removes unused imports in `.js`/`.jsx`.
A later fix belongs in both trees (`allowDeclareFields`, the TS preset only for ts/tsx, the trigger widened to the
jest-hoist names).

Not changed (left for the operator; each changes the lockfile and invalidates `deps-875ab8b8`):
- the four babel packages the transformer requires are not declared in `web/package.json`; they resolve
  transitively (`esbuild-jest`, `@react-router/dev`, jest's `babel-preset-jest`), in both `deps-875ab8b8` and the
  u7w install — the same shape as ragflow_p1;
- `esbuild-jest` is no longer referenced by code but stays in `devDependencies` (also in ragflow_p1).
- Babel output carries no source map into esbuild, so stack-trace lines in suites with `jest.mock` can be offset
  (as in ragflow_p1).
