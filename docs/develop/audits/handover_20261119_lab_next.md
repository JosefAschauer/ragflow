# Lab handover 2026-11-19 → next lab session

Read this file, then the top ledger entries of `docs/develop/go_migration_execution.md`. The standing rules are in
`.claude/CLAUDE.md`, `AGENTS.md` and the memory index. This session is the only writer of the production bug
register. This file supersedes `handover_20261118b_lab_next.md`.

## State

- Branch `spike/go-qdrant-rc1`, head `8166656f1` (not pushed).
- **RC-144 is in the lab and deployed** (merge `3de45dbf8`).
  - Record `audits/rc144_lab_port_20261118/port.md`, rebase prompt L71.
  - 34 vendored files sit at fork `488e7379c` over base `22bb64331`.
  - The live stub check passed: a looping answer gets the repetition notice, and 0 gateway refusals.
  - The handover's open nginx check is closed: `:13000` `/api/v1/system/version` returns 200 after the api
    recreate.
- **RC-206 is closed** (`6dc9dced2` and `7b19f55a2`):
  - The web Jest transformer is ported and its F2–F4 gaps are fixed, with 9 pins.
  - `esbuild-jest` is removed, and the transformer's requires are declared.
  - Lockfile `dd5208c0…`. Install `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules`: Jest 218/218 and
    `vite build` pass on it. `deps-875ab8b8` and u7w no longer match.
- Register this session: RC-144 (prod and lab fixed), RC-206 (fixed), RC-209 to RC-213 (prod, open, from the prod
  session), RC-214 (new, lab), RC-189 re-observed.
- **Lab data kept for re-runs:** the throwaway chat `966f337e…` (`rc144-e3-stub-throwaway`, TCM, every model id
  on the stub), and `tenant_model` `1cf6ecad…` at `model_type` 9 (revert: 1).
  - Script: `audits/rc144_lab_port_20261118/e2e/e2e_rc144.py`. It runs the E-turns through `:13000` with the stub
    in script mode, and nothing is paid for.

## Open, not verified

- **Ingest on the new vendor: CLOSED 2026-11-19, PASS** (`audits/ingest_check_20261119/README.md`). The F-h driver
  ran O1 pages 1–13 with vision and TOC through the strict stub, with run (c)'s exact counts and multiset. A txt would
  have been refused, since the fork admits only PDF and EPUB. The ledger digest check did not run (driver drift since
  rc3).
- **The grounding success path.** The new grounding waves and evidence units have not run live with usable regions.
  The stub answers grounding with plain text, so only the failure path ran.
  - Options: a stub `replies` entry in the region-block format (`harness/answer_stub.py` shows the shape), or a
    real VLM turn, which is paid and needs the operator's OK.
- **RC-144's in-attempt fire point.** The guard is engaged (the answer call arrives as a stream), but the stub
  cannot show whether the stop fired in the attempt or only at the site trim. The vendored pins cover it.
- **Carried over from 20261118b, CLOSED 2026-11-19:** RC-192 unit B is verified in a rendered chat answer at `:13000`
  (RC-201's `smoke_render.py`, PASS). That check found RC-224 (stored answer loses its newlines; suspected, open).

## Next

1. **RC-214: DONE 2026-11-19, deployed** (merge `23470cdb8`, rebase prompt L72). New RC-215 (fork test-order
   pollution) is open. The original item follows: allowlist the fork's test data in `vendor_tool.safe_name` (`*.json` under the test roots and
   `test/fixtures/`, plus the scripts the vendored tests run). Add a `test_vendor.py` pin, then vendor the fixtures
   at their tests' commits. This removes 9 fork-test failures; it needs a design and a review.
2. **RC-134/RC-136: DONE 2026-11-19, deployed** (merge `4bc1af13b`, rebase prompt L73, record
   `audits/rc134_136_pins_20261119/`). The fix was already in through RC-144; five stale pin files moved to
   `488e7379c`. RC-134 passed live on the stub; RC-136 is pins only. New lab follow-up: **RC-216** (fork tests of
   moved code missing or stale in the vendor: 14 RC-166-only base tests, 23 added unit tests), one unit with a
   design and a review. New prod entries from the ragflow_p1 session: RC-217 to RC-219; RC-210/RC-212 amended.
   - **RC-216: DONE 2026-11-19, deployed** (merge `2a551f098`, rebase prompt L74, record `audits/rc216_fork_tests_20261119/`). The tests of
     code still at the base remain; they move with that code.
3. **Open register items,** each needing a design and a review:
   - RC-201: DONE 2026-11-19, deployed (merge `c91758fe2`, lab web `dist-c91758fe2`, rebase prompt L67 amended);
   - RC-224: DONE 2026-11-19, vendored at fork `3aad236e8` and deployed (merge `916a35230`, record
     `audits/rc224_vendor_20261119/`). Follow-up registered as RC-226 (block math at inline size; prod + lab, prod
     confirmed);
   - RC-226: DONE 2026-11-19 in the lab, deployed (merge `2d6ede1e7`, lab web `dist-2d6ede1e7`, rebase prompt L75,
     record `audits/rc226_display_math_20261119/`). Prod open: design and prod steps sent to the ragflow_p1 session;
   - RC-203, RC-204, RC-207, RC-208: DONE 2026-11-19, deployed (merge `26f6b8fcf`, record
     `audits/web_upstream_small_20261119/`); new RC-225 (raw locale keys in the fork forms) DONE and deployed (merge
     `03b3c7791`). Lab web was `dist-03b3c7791`; now `dist-2d6ede1e7` (RC-226).
   - Open from this session: RC-215 (fork test isolation, needs a fork fix); `EnableAutoGenerateItem` is dead code
     (never rendered; a source-anchor test refers to it).
   - **RC-211/218 (with RC-210/212): DONE 2026-11-19, deployed** (merge `d04d36fdf`, rebase prompt L76, record
     `audits/rc211_vendor_20261119/`). Both reviews were in-model fallbacks because Codex was unavailable (spend cap
     on the default account, token refresh on the work account); a real gpt-6-astra pass is optional once Codex works.
     Prod also has RC-226 deployed (`7cfe0ab28`), and RC-201/RC-224 deployed.
   - **RC-227: DONE 2026-11-19, deployed** (merge `8c871ebcb`, lab web `dist-8c871ebcb`, rebase prompt L77). New
     RC-228 (Docling OCR labels have no locale keys; prod + lab, cosmetic). Prod ported RC-207/208/225/227 in code
     (`91cb0cd9b`), web/dist not rebuilt yet.
4. **W6 f2:** the fork dataset create/edit forms in the lab web. See plan_v2 §W6: 16–28 h, and two complex-tier
   reviews because it crosses the wire.
   - Most of f2 already landed as D24 slices A and B (deployed 2026-10-28 `3274618ec` and 2026-10-30 `b9c4011d0`;
     ledger :1058-1116): the fork settings form, create body, chunk-method dialog, and request goldens on both halves of
     the wire. Still open: the browser pass (possible since f1), the TCM-copy first save (operator decision), and the
     slice C items deferred by name (Build now, generate buttons, corpus coverage, tag table, pipelines). Start f2
     with a gap enumeration against plan_v2 §W6 f2, and review it before any code.
5. Later, unchanged: per-field lexical indexing for upstream datasets; the text-to-SQL and GraphRAG units; WP17 at
   the next upstream GA tag. Mythos: nothing before 2026-11-21.
