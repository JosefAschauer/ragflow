# Handover 2026-12-11f (lab session): RC-644 fix round r1 done; RC-649 designed; reviews folded

This handover supersedes 11e. Everything in 10l's "Carried (binding)" section and 10t's open caveats still holds.
The next free register number is **RC-656**.

## Budget rules (unchanged from 11e)

- **LIMIT RULE, standing:** the 5-hour window never passes 99.5 % used, counting running agents. The weekly window may
  reach its limit, but not before midnight. Keep the auto-handover.
- **Temporary, until the Fable reset ~2026-12-12 06Z:** at most ~2 live Fable agents. Implementation runs on Opus or
  Sonnet.

## State

- **Main checkout:** `spike/go-qdrant-rc1`, tip at this file's commit.
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **RC-644 worktree:** `/home/jo/rf/ragflow_go-rc644`, branch `rc644/qdrant-structure`.
  - Commits since the design: `659958f5ae`, `6210ef1093`, `10063a428f` (11e), then `560a46e5c5` (sol r1 F1/F3/F4/F5)
    and `01858999fe` (test plus comment).
  - `.serena/` (new, created by the Codex run) and `.codegraph/` are untracked there: never stage them.
  - Binary: `build-wp17/bin-rc644/ragflow_server`, sha256 prefix `214c2c5d6b96108a`, built at `560a46e5c5`
    (`01858999fe` is comment and test only). Linked by LLD 20.1.8; `--api`/`--ingestor` help works. **Not deployed.**
  - Implementer results (not lead re-run):
    - unit tier ok in 3 packages;
    - integration: datasetartifact `TestRC644*` 12/12, knowledge_compile 14/14;
    - mutants M1-M10 killed as listed in the log.
    - Log: `audits/rc644_fix_round_r1_log.md`.
  - **Fact correction:** the test runner CAN open the real tokenizer pool (the builder ships
    `/usr/share/infinity/resource`). The datasetartifact fixture now opens it, so P11b/c/g run on the real analyzer.
  - **F1 fix, lead-read.** `graphFallbackMatchText(text, tokenize)` tokenizes with `tokenizer.New(kb.Language)`
    (structure writer parity: `tokenizeWikiGraphContent`) before the literal-term guard. On a tokenizer error or
    empty output it falls back to the guarded raw text, the same as the writer.
  - **Design deltas,** to note in `audits/rc644_fix_design_20261211.md` during the merge step:
    - C4 rows "CJK unchanged" and "plain words unchanged" no longer hold: every engine now gets the analyzer's
      tokens.
    - P11c and P11d are now tokenized, and P11g is new. P11f no longer kills the space-split mutant; unit pin U3 does.

## Done this session

- **RC-649:** the ordering hazard is lead-verified, and the class is now **A-candidate** (`ea88312ed7`).
  - Enumeration sol r1 came back REVISE; its F1 BLOCKER is lead-verified. A "Corrections" section, binding on the
    design, is at the top of the enumeration (`7a30e2c5ca`).
- **RC-649 design:** `audits/rc649_fix_design_20261211.md` (Fable; saved verbatim from a read-only Plan agent;
  `f255edd129`).
  - Eight units:
    - U0 is the P0 reproduction (gate).
    - U1 (a0) gives re-parse a full compiled-row delete, publishing first.
    - U2 (a1) folds leftover inflight to the backlog head.
    - U3 adds the counter, the terminal state and the migration.
    - U4 is RC-652 and U5 is RC-653.
    - U6 and U7 are RC-654 and RC-655.
  - Eleven operator questions, OQ1-OQ11, are in §3.
  - **A sol design review is running/was started** (`audits/rc649_design_review_sol_r1.md`). If the file is
    incomplete or missing, re-run it: it was launched at the end of the old session and its report went to that
    session.
- **RC-650:** enumeration sol r1 came back REVISE (U1 is lead-verified: `loadWikiCompilerParams` reads
  `doc.ParserConfig`, never `fork_document_config`). **Order: RC-644 → RC-649 → RC-650** (U7 is a hard prerequisite).
- **Register, new entries:**
  - RC-651: ES scroll reader accepts a partial page. Class C.
  - RC-652: contribution commit unfenced. B.
  - RC-653: toggle publish order. B, consumer-reconcile shape.
  - RC-654: compile event after a STOPPED settle and lost publishes. B; its effect is SUSPECTED.
  - RC-655: `publishEntry` returns the notify error after commit. B.
- **RC-644 diff review sol r1:** `audits/rc644_diff_review_sol_r1.md`, REVISE (F1 MAJOR, F2-F5 MINOR). F1/F3/F4/F5
  are lead-verified and fixed in r1. F2 is RC-651.

## Next, in order

1. **RC-644 round 2, the last:** one narrow sol pass (`codex-code-reviewer`, TIER regular) on
   `git -C /home/jo/rf/ragflow_go-rc644 diff 10063a428f..01858999fe` only. Named questions:
   - Do the F1/F3/F4/F5 fixes close r1's findings?
   - Document-route language mismatch: compiled document rows are tokenized in the pipeline's `lang` (the
     `productsToChunkDocs` path, default English) while the fallback uses the KB language. Is that a defect, and
     what should the fallback use?
   - Do Infinity and the SQL engines handle the tokenized text with backslash guards?

   Then: verify, fold (no round 3), and record the remaining risk as a regression or pre-existing.
2. **Merge and deploy RC-644:**
   - Merge main into the branch first, then ff-merge.
   - Note the design deltas above in the design doc.
   - Recipe: memory `reference_lab_go_binary_deploy.md`.
   - Preflight: no RUNNING ingestion; count the artifact_enrichment task rows.
3. **§4 acceptance of the RC-644 design**, plus explicit keyword cases on the deployed binary: `-foo`, `foo-bar`,
   and one CJK query, with the lab tokenizer. Then mark RC-644, RC-648 and G2 FIXED.
4. **RC-649:**
   - Fold the design review (two rounds max).
   - Put OQ1-OQ11 to the operator; the recommendations are in the design's §3 table.
   - Build U0 first. P0 must be seen red on the post-RC-644 base before the A class stands.
   - U1/U2/U3-core/U4/U5/U6 are not blocked by questions. U7, U3's re-arm and retry rules, and U2's cancel/restore
     part are blocked.
5. **RC-650:** the shape X design, folding enumeration review U1-U10, after RC-649's design.
6. Carried: the corner gold set (C4 in 10l), the E24 write-path design, and 10l's unrelated findings.
7. Leftovers from 11b are still deletable: `/home/jo/rf/ragflow_go-u9`, `build-wp17/u9-work` and `u9fix-work`.
