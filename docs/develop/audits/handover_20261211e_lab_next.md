# Handover 2026-12-11e (lab session): RC-644 built, waiting for its diff review

This handover supersedes 11d. Everything in 10l's "Carried (binding)" section and 10t's open caveats still holds.
The next free register number is **RC-651**.

## Budget rules (operator 2026-12-11; memory `feedback_fable_implementer_split.md`)

- **LIMIT RULE, standing:** the 5-hour window never passes 99.5 % used, counting agents that are still running.
  The weekly window may reach its limit, but not before midnight. Keep the auto-handover.
- **Temporary, until the Fable reset ~2026-12-12 06Z:** Fable 5 burns credits very fast. Use it only where it clearly
  speeds things up, with at most ~2 live Fable agents. Implementation runs on Opus or Sonnet. Check the usage-limits
  hook line before each fan-out.
- The prod session has been told all of the above.

## State

- **Main checkout:** `spike/go-qdrant-rc1`, tip at this file's commit (after `f66545c6ef`).
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **RC-644 worktree:** `/home/jo/rf/ragflow_go-rc644`, branch `rc644/qdrant-structure`, indexed.
  - Commits: `659958f5ae` (C1 guards and C2 markers, RC-648), `6210ef1093` (C3 `fields_cover_rows` and C4 literal
    terms), `10063a428f` (P17).
  - Implementer report (Opus):
    - every §3 pin is green on real qdrant-go: knowledge_compile integration 14/14, datasetartifact 11/11;
    - the unit tier of 6 packages is ok;
    - every mutant M1-M20 is killed;
    - P0/P0b were red on the unfixed code first.
  - The build is `build-wp17/bin-rc644/ragflow_server` (sha256 prefix `8de167a0776f71b8`), linked by LLD 20.1.8, and
    `--api`/`--ingestor` help works. **It is not deployed.**
  - Integration env: `RAGFLOW_GO_TAGS=integration GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private
    U7IT_QDRANT_URL=http://172.20.0.2:6333`. The runner's exit 1 comes from the known missing `deepdoc/native`
    PNGs.
  - The scratch logs and mutants in the old session's scratchpad (`/tmp/claude-1000/s/167057852473/scratchpad/`) may
    be gone.
  - **Deviations to put to the reviewer:**
    1. C4 splits on every Unicode space, not only U+3000.
    2. C3 accepts any subset of the indexed names under the key, boosts included.
    3. A second integration-only seam, `knowledge_compile.WriteMergedStructureForIntegration`.
    4. Hand-inserted rows for P11d and P17.
    5. The service guard takes the engine type as an argument.
    6. The pins skip when their env is unset.
    7. `forkmode.Init("qdrant")` is not restored in the test process.
  - **Open risks:**
    - The content-hit pins ran on untokenized content, because the test runner has no tokenizer pool. §4 is where to
      see it with a real tokenizer.
    - C4's backslash escape also reaches Infinity and the SQL engines, which was not verified.
- **Lab app:** unchanged since 11b (binary `b781929f…`, web `dist-f9fbdd678`).
- **Leftovers from 11b, still deletable:** `/home/jo/rf/ragflow_go-u9`, `build-wp17/u9-work` and `u9fix-work`.

## Done this session

- **Operator decisions, all recorded in the register:**
  - RC-644 shape (a) is ordered, with RC-648 riding as B.
  - Wiki on Qdrant is go-live, so G2 is an A-candidate.
  - RC-650 is go-live for fork-profile too, so it is an A-candidate: shape X, trigger on every parse, no fork
    retrieval inclusion.
- **Prod relay:** RC-634 is recorded as FIXED and LIVE in prod.
- **RC-644 design:** `audits/rc644_fix_design_20261211.md` r1. Sol r1 came back REVISE with F1-F5, all folded.
  Review: `audits/rc644_design_review_sol_r1.md`.
- **Register:** RC-649 C → B (its own unit). RC-650 is new.
- **Enumerations (Fable; neither reviewed nor lead-verified):**
  - `audits/rc650_enumeration_20261211.md`. It recommends shape X and corrects a premise: a bound fork-profile
    document is refused at admission, not silently ignored.
  - `audits/rc649_enumeration_20261211.md`. It recommends a0-a3 with a `claim_attempts` column, and finds the
    ordering hazard **real and destructive**: a stale `doc_deleted` can wipe a re-parsed document.

## Next, in order

1. **RC-644 diff review:** `codex-code-reviewer`, sol (regular), on `1532bf000c..10063a428f` in the worktree. Name the
   deviations and risks above. Optionally one strong pass on C2's error and retry path, only if sol flags concurrency.
   Verify each finding, fold it, and use at most two rounds.
2. **Merge and deploy RC-644:**
   - Merge main into the branch first, then ff-merge.
   - Deploy recipe: `reference_lab_go_binary_deploy.md`.
   - Run the preflight: no RUNNING ingestion, and count the artifact_enrichment task rows.
3. **Acceptance §4 of the design:**
   - the U8 structure compile on a throwaway upstream dataset, with the chat stub script mode and the lab embedding;
   - the P0 runtime check (delete a compiled document on a wiki dataset; the log reaches COMPLETED);
   - the RC-645 re-check with a populated timeline first;
   - the log scan and the retrieval smoke.
   Then mark RC-644, RC-648 and the G2 path FIXED in the register.
4. **RC-649:** verify the enumeration's ordering verdict by lead-read (`document_parse.go:514-529`,
   `consumer.go:751-761`, `writer.go:1294-1297`, and `scheduler.go` claim and reclaim). If it is real, re-check the
   class. Then review the enumeration (sol), write the design (the operator's open questions Q1-Q6 come from it), and
   build. It has a schema change, so it needs a `MigrateForkSteps` step and `--migrate`.
5. **RC-650:** review the enumeration (sol), then write the shape X design (sequenced after RC-644, with RC-649).
   Interim: dataset create and update store the binding key with no check (§4 of the enumeration).
6. Carried: the corner gold set (C4 in 10l), the E24 write-path design, and 10l's unrelated findings.
7. **Register:** RC-639, RC-640, RC-645 and RC-646 are C. RC-647 is D. RC-648 rides with RC-644. RC-649 is B. RC-644's
   G2 path and RC-650 are A-candidates.
