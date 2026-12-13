# Handover 2026-12-13f (lab session): RC-710 diagnosed; the fix unit is next

This replaces 13e. The next free register number is **RC-712**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks (on exit 2: commit the handover, no
  handoff tool, tell the operator);
- Sonnet for coding agents when good enough;
- Terra r1 and Neon r2 for reviews.

## Done this session (13f)

- **RC-710 diagnosed.** Record `audits/rc649_acceptance_20261212/rc710_diagnosis.md`; register RC-710 and the ledger
  are updated.
  - **Cause:** one batch reads a document's status twice. Classification reads it with `documentStatuses`. The Wiki
    page load reads it again with `enabledDocumentIDs` (`reader.go:455`, upstream #20154).
  - **Why it sticks:** `commitWikiContributions` stores the contribution built from the unfiltered
    `LoadDocProductsByDocs`. A disable that commits between the two reads leaves the contribution stored with no
    merged page, and later enables are no-ops.
  - **Pre-existing, widened by U5.**
    - Deterministic matrix: `TestRC710Diag`, branch `rc710/diag` `0ce94ca077`, worktree `/home/jo/rf/ragflow_go-rc710`.
      It fails by design: it encodes the invariant the fix must restore.
    - The `[E]|[D,E]` split fails under the base event rule too.
    - S-1 fails only under U5 (no healing retraction).
  - **Mirror direction:** a retraction whose page load sees an enable re-adds pages with no contribution. The next
    enable heals it.
  - **Prod:** no runtime twin. Class **A**.
  - **No lab rerun.** The race is timing-dependent, and the A6 log timeline is consistent.

## Next

1. **RC-710 fix unit.** Write a design first and send it to Terra r1.
   - **Goal:** one status decision per batch, covering both directions. Options:
     - (a) The page load takes the batch's classification: completed documents in, retracted documents out, others
       by the DB filter.
     - (b) The stored contribution follows the pages actually loaded.
     - Weigh: (a) keeps the contribution as the source of truth and needs no second read for batch documents.
   - **Pins:** start from `rc710_diag_test.go` (its cells become the fix's pins, with mutants). Add the mirror cell as
     an explicit assertion.
   - Impact analysis first: the callers of `LoadDocumentWikiPagesBySlugs` and `enabledDocumentIDs` (CodeGraph +
     Serena).
     - `enabledDocumentIDs` has two callers: the page load (`reader.go:455`) and `loadActiveDocumentWikiPages`
       (`writer.go:1881`, the graph projection, a third status read per batch).
     - The design decides whether the graph follows the batch's decision.
   - The diagnosis record and the test are unreviewed. The fix design's Terra r1 brief includes them.
   - RC-709 is related: same invariant, different trigger. Keep it separate unless the design shows that one change
     covers both.
2. **After the fix is deployed:** re-run A6 S-1 (`a6.sh` steps 0-2, re-take the references with d5) to close RC-649
   A6.
3. U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## State notes

- **Worktrees:**
  - `/home/jo/rf/ragflow_go-rc710` (`rc710/diag`): the fix unit can branch from it or reuse it.
  - `/home/jo/rf/ragflow_go-rc649` (`rc649/u5`): no longer needed; U5 itself needs no fix. Remove it when
    convenient.
  - Neither has a CodeGraph index (`codegraph init <worktree>` before briefing an agent).
- **Test runner:** `WT=<worktree> bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test -v
  -run '^TestRC710Diag$' ./internal/ingestion/knowledge_compile/` takes about 1 min.
- **Fixture:** W `completed`/0; d1-d5 enabled and compiled; d2 = `E_REF` (references predate d5: re-take them). No stub
  run is active.
- **Main checkout:**
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` is the operator's change: leave it unstaged.
