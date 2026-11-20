# Lab handover 2026-11-20 → next lab session

Read this file, then `audits/w6_f2_gap_20261120/enumeration.md`, then the top ledger entries of
`docs/develop/go_migration_execution.md`. Standing rules: `.claude/CLAUDE.md`, `AGENTS.md`, the memory index. This
session is the only writer of the production bug register. Supersedes `handover_20261119_lab_next.md` (its items 1-3
are done; item 5 is unchanged and repeated below).

## State

- Branch `spike/go-qdrant-rc1` (not pushed). This session: docs-only commits (register, W6 f2 enumeration, this file).
  No code, no deploy. Lab web still `dist-8c871ebcb`.
- Register this session (from the ragflow_p1 session): RC-207/208/225/227 DEPLOYED in prod 2026-11-20 (prod record
  `b4020531b`, bundle grep, no browser check). RC-228 fixed in prod code (`b1f45ee4d`, en + zh keys, prod pin requires
  both, no string-default skip), deployed in prod 2026-11-20 (record `919be195f`). Prod's next item: RC-209 design.
- Codex is unavailable on both accounts (spend cap on the default account; token refresh on the work account). Reviews
  run as the reviewer agent's in-model fallback; say so in each record.

## W6 f2 (handover 20261119 item 4)

Enumeration `audits/w6_f2_gap_20261120/enumeration.md`, review r1 SHIP WITH FIXES, applied (`c408c7adb`). Stale
handover items corrected there: the TCM-copy first save was done 2026-10-30; Go has served coverage since 11-11.

Next units, in this order:
1. **U1 browser pass** (evidence only, no code): Playwright beside `audits/w6_f1_lab_web_20261118/smoke_rc191.py`
   (headless system Chrome, `:13000`, lab account from the secret file). Throwaway fork dataset: create dialog →
   settings save → chunk-method dialog save; check request bodies and stored rows; delete the throwaway. The Python
   that ran the f1 smoke has Playwright; host `python3` does not. Find the interpreter first.
2. **U2 lab web text fixes** (regular-tier review): RC-228 (take prod's zh values verbatim from the register entry; drop
   the lab pin's string-default skip for `ocr-options-form-field.tsx` once the keys exist), delete `EnableAutoGenerateItem`
   (move the two source-anchor end markers in `artifact-enrichment-toggle.test.ts:44, :78`; drop the `NOT_RENDERED`
   entry in `locale-keys.test.ts:15`), and the `common-item.tsx:500` tooltip that names a missing "Build now". Send the
   lab result to the ragflow_p1 session.
3. **U3 corpus gaps page** (design first, complex-tier review; branch after U2 merges because both edit en/zh): the
   Go answer adds the `unprobed` bucket and `failed_queries`; render them. Reuse the lab's `listSymbolMaps` /
   `use-symbol-maps.ts`. A coverage run costs embedding calls only (no LLM); use a throwaway or the TCM copy with an OK.
4. **G9 enrichment stamp:** first check whether the lab document list answers `artifact_enrichment_version`.

Deferred: G4/G5 (Build now, generate buttons; GraphRAG unit, D6), G7 (F20 pipelines), G6 tag table (operator
2026-11-20: port only if needed; prod has 0 tag sets and the lab refuses them, so it waits for tag-set admission).

## Later, unchanged

Per-field lexical indexing for upstream datasets; the text-to-SQL and GraphRAG units; WP17 at the next upstream GA
tag. Open register items from earlier: RC-215 (fork test isolation). Mythos: nothing before 2026-11-21.
