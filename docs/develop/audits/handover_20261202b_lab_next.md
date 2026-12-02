# Lab handover 2026-12-02 (b) → next lab session

Supersedes `handover_20261202a_lab_next.md`. Its runtime section still holds:
- api, ingestor and admin run Go `23c090b5`; web `dist-da41bb363`. Nothing was deployed this session.
- The operator decision "merge only on releases" (WP17 at the next GA tag) stands.
- This session remains the only writer of the production bug register.

## Since (2026-12-02 a)

- **P-PARSERS T0 enumeration approved.** Record `audits/p_parsers_20261202/ENUMERATION.md`, with `review_r1.md` and
  `review_r2.md`.
  - Sol r1 REVISE, then r2 APPROVE WITH CHANGES. Both were applied, and the review cap is reached.
  - Key facts:
    - `figure_description` blocks 7,960 production documents (7,771 active).
    - The model calls run in parse mode, which has no model transport today.
    - The tenant `img2txt` defaults are composite names. Go's `Image2TextConfig` resolves ids only.
    - The figure path has four error layers. In the lab, two of them hang the `@timeout` worker on a
      `BaseException`; the chain is verified, not executed.
- **Register:**
  - RC-383 (class B, P-PARSERS): the Docling-to-MinerU fallback fails in parse mode.
  - RC-139: the prod fix `0b46fcc67` is recorded, not live.
- **Commits:** `3f8ab8fc1`, `3c65ae944`, `446277078`, `8afba404e`, and the ledger/handover commit.

## Next (lab)

1. **T1 design** (image-model slot in parse mode). It is a hard cross-boundary design, so use Fable for it (memory
   `feedback_fable_implementer_split`).
   - Inputs: ENUMERATION.md section "Proposed units", T1, including its verdict sites, the resolver order, the key
     source and the four error layers with one pin each.
   - RC-383: put the fix in T1 or a named follow-on, or refuse the fallback by name. Either way, record the choice.
   - Review: sol on the design; one astra pass on the code diff (wire contract and verdict state).
   - Implementer: one long-lived agent in `/home/jo/rf/ragflow_go-p-parsers` (create it by hand, then run
     `codegraph init`).
2. T2 (chat extras) after T1, in the same worktree. Then the parser branches in census order: book, picture, `.doc`
   and docx, text family, `parent_chunks`, non-local layouts.
3. Still in go-live order after P-PARSERS: the RC-68 fix (P-SYNC, class B), P-RFCHAT, P-SYNC, P-DEPLOY. Then P-RC267
   (class B).
4. Open from the triage: RC-97 (UNSETTLED), RC-328, and the 15 stale register texts.

## Operator questions (asked, not blocking T1 and T2)

1. **Phase 8 re-ingest:** re-describe the figures of up to about 7,800 active documents with mimo on OpenRouter (a
   paid run), or carry the stored descriptions over (that needs a design)?
2. **T3 timing** (ingestor cloud egress for parse): with P-DEPLOY, or right after T1 and T2?

Waiting on others: the prod session's RC-139 restart (operator OK) and its live note.
