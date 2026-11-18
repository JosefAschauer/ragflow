# RC-206 unit 2 review: final
Reviewer: codex gpt-6.1-sol (profile: default). Every claim was checked again locally with node probes.
Verdict: SHIP WITH FIXES (both fixes are Low and optional)

F1 Low web/package-lock.json:2: "name" changed from "web" to "lockgen" (name of the scratch directory; package.json has no name). The next npm install in web/ flips it back. Fix: restore "web", which changes the md5 from db0c7d58 (cited in README:73,76,90 and in the deps directory and audit file names).
F2 Low web/jest-esbuild-transformer.test.ts:39-52: no pin kills onlyRemoveTypeImports:true for ts/tsx. The probe mutant passes 7/7, and only an extra case (a type-only named import must be elided) fails it. Fix: add that case or make Thing type-only in p1.
F3 Low web/jest-esbuild-transformer.test.ts:107-116: the "esbuild alone" pin also passes with babel forced on (Codex). Its name overstates what it checks.
F4 Low docs/develop/go_lab_rebase_prompt.md:3851: the L70 heading still says "babel only for `jest.mock(` files", but the body at 3856 lists the wider trigger.
Clean: lockfile (147 removed, 0 added, 0 changed, root diff exact, 0 unresolved, no web import of a removed top-level name); all 129 triggered files compile; the regex matches the same set as the old trigger; allowDeclareFields affects excel-source-locate.test.ts:62 onload? and handle-readd-group-node.test.tsx:41 m22 (full suite green); mutants for isTSX, regex, allowDeclareFields and onlyRTI=false are each killed by exactly one pin.
