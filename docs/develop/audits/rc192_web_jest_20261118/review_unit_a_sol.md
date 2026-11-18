# RC-192 Unit A review (0d29a5fff) — FINAL
Reviewer: codex gpt-6.1-sol (profile: default); findings verified locally.
Verdict: SHIP WITH FIXES

F1 UNIT A edit-next/utils.test.ts deletion — FIX, Medium, VERIFIED (both reviewers).
upstream 513e2c61b renames (100%) the test to web/src/components/compilation-template-group/utils.test.ts; it is not a deletion (units.md:43 is wrong).
sortSectionNames is live at compilation-template-group/utils.ts:308, called from hooks/use-builtin-template.ts:44; no other pin. Fix: restore the test there with import './utils'.

F2 Harness jest-esbuild-transformer.cjs:22 `ock(` — real defect, pre-existing, lab-only FORK-LOST (prod web/jest-esbuild-transformer.cjs:21 uses includes('jest.mock(') + its own babel preset-typescript). Register as a lab harness item, not a production bug.

Deviations 1-4 acceptable. Everything else clean (see report).
