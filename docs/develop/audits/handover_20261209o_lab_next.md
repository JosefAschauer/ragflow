# Handover 2026-12-09o (lab session): WP17 U4 closed; next is U10

Supersedes 09n.

## Items still open from earlier handovers
- RC-603 is open. Settle it at U14, or at the next unit that writes `runTask`'s completion tail.
- The web jest `node_modules` symlink is missing in the wp17 worktree (see 09l).
- `AGENTS.md` in the main checkout is modified and is not ours. Leave it unstaged.

## Status
- **Next free register number: RC-611.**
- **Reviewers:**
  - Neon is out of quota until about 2026-12-12 23:00Z.
  - Codex sol and astra both work. Astra ran today: Codex 0.175.0, `-m gpt-6-astra`.
- **Reviewer rule (operator decision 2026-12-09, `feedback_review_policy.md`):** Serena stays ON for the Codex reviewer,
  limited to reference lookups.
  - Pass the prompt inline.
  - Use CodeGraph first.
  - Check the md5 of `.serena/project.yml` before and after each run.
- **Operator approvals today:**
  - The U12 reindex (PLAN U12 row and operator items).
  - On the prod side, the RC-575/577/578 build, recorded in the register.

## Done this session
**Enumeration r3a** (main checkout `97081e746`), applied by the lead while writing the brief:
- RV-1 readable-set calls take the stored dataset ids;
- `Release` is already deferred;
- the §6 (d)-all row is corrected.

Brief: `inputs/u4/brief_callers_implementer.md`.

**U4 callers/RV unit:** wp17 `a6ad1c9b9`, parent `66e460a7e`, 20 files, not pushed.
- The lead checked from the logs: full unit tier 189 `ok` / 0 FAIL (`build-wp17/u4-work/callers/full_unit2.log`). The
  MySQL tier H-coll ×4, `TestDBStoreMySQLCollation` and `TestGoldensMySQL` pass (`hcoll_mysql2.log`).
- 30 mutants are red. The H-blank survivor is explained: the guard is live code, and the report was corrected.
- The implementer found and fixed a real bug: an `APITokenUser` NULL scan.
- **Astra r1 ACCEPT**, no round 2. Records: `review_u4callers_astra_r1.md` and `inputs/u4/review_callers_dispositions_r1.md`
  (`b03bf1a0a`, `0afc7fcf3`).
- Lab DB precheck: clean.
- PLAN U4 row: **CLOSED**.

**Register:**
- RC-604 binding note (`d7696efac`);
- RC-610 (D, prod severity Low) with prod facts on RC-577 and RC-578 (`daded27e4`);
- owner updates for RC-598, RC-606 and RC-607, plus the RC-575/577/578 plan approval (`ff265d6da`, `52673ef29`);
- prod acks sent.

The throwaway worktree `ragflow_go-u4tag` is removed. Its diff was identical to the saved `m3.diff`.

## Carried (binding)
- **U13 deploy preflight:** re-run the four read-only lab-DB queries in `review_callers_dispositions_r1.md`:
  - documents with a blank owner;
  - the maximum documents per dataset;
  - `api_token` rows with a blank user;
  - documents owned by someone else in private datasets.

  A blank-owner document would answer code 100 on fork `/retrieval`.
  - Fifth query: document ids against `idPattern`. Today 0 of 116 fail.
  - The dataset-product check: are there chunks with `doc_id == kb_id` in fork-profile datasets? RV-1 does not keep
    them in a narrowed scope; see the dispositions.
- **Named gap:** no MySQL cell covers the RV-2 `APITokenUser` NULL scan; it is pinned on SQLite only. Add it at U14.
- **Operator option (not scheduled):** an id-set comparison in `implicitScope` (F2 hardening). D8's flip condition is
  not hit; the reason is in the dispositions.
- **U14:**
  - Add the L29 edges F1 (the readable-set `IN` size) and F2 (the `implicitScope` count race).
  - Add RV-3's status line at `go_lab_rebase_prompt.md:4856`.
  - Fix the `:2028` history wording only if U14 rewrites L29 anyway.

## Next, in order
1. **U10:** the D6 follow-up (PLAN §7 U10 row): lab-written error values that reach response bodies, with per-site
   redaction and pins. Start with the enumeration, as its own deliverable reviewed before any code (first-shot rule).
2. Then:
   - U11 (`--port` fix);
   - U12 (title boosts ^2, reindex approved);
   - U14;
   - U13a;
   - U13 (deploy; the precheck above);
   - U15 (merge-back).
