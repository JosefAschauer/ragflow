# RC-206 review — final
Reviewer: codex gpt-6.1-sol (profile: default), findings verified and re-severitied by Claude probes
F1 Low  web/src/components/model-tree-select.test.tsx:33-35 stale comment ("this suite's transformer rejects a type that arrives through a value import") - VERIFIED
F2 Low  web/jest-esbuild-transformer.cjs:33 isTSX false for .ts -> .ts with JSX + jest.mock( fails (old OK) - VERIFIED latent, 0 files
F3 Low  web/jest-esbuild-transformer.cjs:21 trigger narrowed: jest.unmock/deepUnmock-only or aliased jest no longer hoisted - VERIFIED latent, 0 uses
F4 Low  web/jest-esbuild-transformer.cjs:29-35 preset-typescript drops bare class fields (`field;`) in jest.mock files, contrary to tsconfig useDefineForClassFields:true and to esbuild on non-mock files; .js/.jsx lose unused imports - VERIFIED latent (only class with field assigns it in ctor)
Verdict: SHIP WITH FIXES (F1 one-line comment; F2-F4 record as known gaps, identical in ragflow_p1)
