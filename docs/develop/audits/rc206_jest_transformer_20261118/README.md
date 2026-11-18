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

Kept: babel output carries no source map into esbuild, so stack-trace lines in suites with hoisted calls can be
offset (as in ragflow_p1).

## Unit 2 (operator, 2026-11-18: "if something has no use, it goes", and every found bug gets fixed)

- Dependencies: `esbuild-jest` is removed. The packages the transformer `require`s are declared as
  devDependencies at the versions already resolved: `@babel/core` ^7.28.5,
  `@babel/plugin-transform-modules-commonjs` ^7.27.1, `@babel/preset-typescript` ^7.28.5,
  `babel-plugin-jest-hoist` ^29.6.3, and `esbuild` ^0.25.12 (it was undeclared too).
  - Lockfile `875ab8b8…` → `dd5208c0…`, made with `npm install --package-lock-only --legacy-peer-deps=false`
    in a scratch directory named `web`. `package.json` has no `name`, so npm takes the directory name. The first
    run, in `lockgen/`, wrote `"name": "lockgen"` (`db0c7d58…`; review r2 F1); the second run is identical apart
    from the name.
  - Compared by package set: 147 entries removed (esbuild-jest's jest-26 tree), 0 added, and no field of any
    remaining entry changed.
  - New complete install: `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules`
    (`npm ci --legacy-peer-deps=false`, made as `deps-db0c7d58` and renamed; the name field does not change the
    install). It has no `esbuild-jest`, and the declared packages resolve at the same versions.
  - `vite build` on it succeeds (to a scratch directory). The served bundle is unchanged, because this is test
    tooling only.
- F2–F4 fixed in `web/jest-esbuild-transformer.cjs`:
  - The trigger is every call jest-hoist hoists. The regex
    `\bjest\s*\.\s*(mock|unmock|deepUnmock|enableAutomock|disableAutomock)\b` also covers a generic
    `jest.mock<T>(` and a call split across lines. Over-matching only costs a babel pass.
  - `isTSX: true`, matching esbuild's tsx loader for `.ts`.
  - `allowDeclareFields: true`, so a bare class field stays.
  - `onlyRemoveTypeImports` for `.js`/`.jsx`, so value imports keep their side effects.
  - The unused `config`/`opts` parameters are dropped.
- Pins: `web/jest-esbuild-transformer.test.ts` (node environment, because esbuild refuses jsdom's TextEncoder).
  There are 9 cases, one per input shape:
  - tsx with an imported type and JSX; ts with JSX;
  - `unmock` only; a generic `jest.mock<T>(` split across lines;
  - a bare class field with and without a mock;
  - js with an unreferenced import; ts with a type-only import (elided);
  - `jest.mock(` in a comment only; no jest calls.
  - Before the fix (`u2_pins_before_fix.txt`), 4 of the first 7 fail: F2, F3, F4 field, F4 js import.
  - The generic split-call pin fails under the first regex (`u2_pins_r2_before_regex.txt`). Final: 9 of 9
    (`u2_pins_r2_after_regex.txt`).
  - The sol mutation probe kills each option with exactly one pin. The type-only pin closes r2 F2
    (`onlyRemoveTypeImports` forced on for ts). Review r2: `review_sol_u2.md`, SHIP WITH FIXES; F1–F4 are folded.
- Gate: `npx jest --no-cache` on `deps-dd5208c0`, 218/218 suites and 1615 tests
  (`u2_jest_full_deps_dd5208c0.txt`). oxfmt and oxlint are clean on the changed files.
