# Handover 2026-12-11g (lab session): RC-644 merged and deployed; RC-649 design revised (r1)

This handover supersedes 11f. Everything in 10l's "Carried (binding)" section and 10t's open caveats still holds.
The next free register number is **RC-659**.

## Budget rules (unchanged)

- **LIMIT RULE, standing:** the 5-hour window never passes 99.5 % used, counting running agents. The weekly window may
  reach its limit, but not before midnight. Keep the auto-handover.
- **Temporary, until the Fable reset ~2026-12-12 06Z:** at most ~2 live Fable agents. Implementation runs on Opus or
  Sonnet. Weekly was ~75 % at 11:00Z.

## State

- **Main checkout:** `spike/go-qdrant-rc1`, tip at this file's commit.
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **RC-644 is merged** (ff to `7feba83043`) **and deployed** 10:41Z. Details are in the register's "RC-644 diff review
  sol r2" record:
  - binary `214c2c5d6b96108a` in api, ingestor and admin;
  - no migration;
  - DB dump and old binary saved under `ragflow-go-lab/backups/*pre-rc644-20261211T104113Z*`;
  - log scan clean, and the retrieval smoke gave 200 / 30 chunks on music, Psychology and TCM.
- Lab dataset ids:
  - music `fb3d6b9e7c4811f1b87fb7e4956d8186`;
  - Psychology `119fa2d4b2a511f181271de208d4ec14`;
  - TCM `415b04a62bad11f1b4cf95d41b044d0b`.
- The worktree `/home/jo/rf/ragflow_go-rc644` (branch `rc644/qdrant-structure`, fully merged) can be removed once the
  acceptance needs no rebuild from it.
- The u9 leftovers are deleted: the worktree, branch `lab/u9-localechunk` (merged), `build-wp17/u9-work` and
  `u9fix-work`.

## Done this session

- **RC-644 diff review sol r2, the final round:** `audits/rc644_diff_review_sol_r2.md`, APPROVE WITH NOTES.
  - r1 F1/F3/F4/F5 are closed.
  - The document-route language question is not a defect. Ingestion sets `lang` from `KB.Language`
    (`pipeline_executor.go:1585`, lead-read).
  - Remaining risk, registered:
    - RC-656: a language change does not re-tokenize rows. C.
    - RC-657: possible Infinity `original_query` option injection. SUSPECTED, C.
    - RC-658: SereneDB stray `\`. C, cosmetic.
  - The Infinity `\-`/`\+` handling is unverified (low; the lab engine is Qdrant).
  - The design deltas are written into `rc644_fix_design_20261211.md` §8.
- **RC-649 design review sol r1:** `audits/rc649_design_review_sol_r1.md`, REVISE. It was the previous session's
  agent; this session's duplicate was stopped.
- **RC-649 design revision r1** (Fable): `audits/rc649_fix_design_20261211.md`, now 675 lines with a fold table at
  the top.
  - All ten findings are folded, with no REJECT, but they are **not lead-verified line by line**. The reviewer
    verified them, and the Fable agent re-read each one before folding.
  - New unit: U8 (RC-655), ahead of U1.
  - New dependencies: U2 → U4 and U3 → U4.
  - New operator questions: OQ12 (A9, dirty-revision bump at re-parse) and OQ13 (A10, a corrective status event on
    revert).
  - The register records it under RC-649. RC-655 now points to U8.

## Next, in order

1. **RC-644 §4 acceptance** on the live, unaccepted binary. It goes first because RC-649's U0 must be red on this base.
   - Steps: `rc644_fix_design_20261211.md` §4, 1-4 (U8 runtime compile, P0 runtime, RC-645 re-check, log scan and
     smoke).
   - Keyword cases with the lab tokenizer: `-foo`, `foo-bar` and one CJK query.
   - **Plus one non-English cell:** a throwaway KB with a non-English language and one keyword case. It is the only
     cell that can catch a document-row versus fallback language mismatch; the three test datasets are all English.
   - Then mark RC-644, RC-648 and G2 FIXED.
   - It is a long run: a throwaway upstream dataset, the chat stub in script mode (D6: no paid LLM), and the lab
     embedding model.
   - Scan logs with `rtk proxy docker logs` (plain `docker logs` is summarized) and keep a positive control.
2. **In the background, alongside 1: RC-649 design review r2, the final round.** One sol pass (`codex-code-reviewer`,
   TIER regular), scoped to the r1 fold table and the sections it changed. Named questions:
   - Do the folds close F1-F10?
   - Are A9/U1 step 0 and A10/U5 sound, and do they list every writer they reach?
   - Is K5 a real takeover pin?
   - Can every pin marked RED in the Base column actually be red?
   - Do not re-review the r1 "Verified clean" items.

   Then fold (no round 3), record the remaining risk, and register candidates C1-C4 from the design's last section
   (C5 is closed by U5). The r1 folds were not lead-verified line by line; spot-check the BLOCKER/MAJOR ones while
   folding r2.
3. **Put OQ1-OQ13 to the operator** (§3 table, with recommendations).
   - What is blocked and on what: read the revised design §1 and the "blocked" marks in §2. Do not trust a list here.
   - Revised order (§1, lead-read): U0, U8, U1, U2, U3, U4, U5, U6.
   - Dependencies: U0 → U1/U2; U8 → U1; U2 → U3; U2/U3 → U4; U5 and U6 independent; U7 blocked on OQ11.
   - U1 step 0 hangs on OQ12 and U5's corrective event on OQ13.
4. **RC-649 build:** U0 first, which must be red on the post-RC-644 base (the current main). Then by dependency. Use
   one long-lived implementer in its own worktree (`/home/jo/rf/ragflow_go-rc649`, then `codegraph init`). U1
   deploys api and ingestor in one stop (§1).
5. **RC-650:** the shape X design, after RC-649's design.
6. Carried: the corner gold set (C4 in 10l), the E24 write-path design, and 10l's unrelated findings.
