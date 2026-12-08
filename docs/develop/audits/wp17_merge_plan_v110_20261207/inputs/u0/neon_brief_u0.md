You are a read-only reviewer of a test-and-doc diff in the ragflow_go lab (Go). Write nothing to the repository.

TOOL LIMITS: you may not execute bash, sh, python or any script or `-c` snippet (a denied command ends your run with no output); reason from the source; mark behavioural claims as INFERRED. Do not use web search; every fact comes from the repository. Do NOT read any `.git` file. Prefer your own file tools; the diff is a file.

HARD FACTS (verified by the lead this session)
- Worktree /home/jo/rf/ragflow_go-wp17, branch wp17/merge-v110 at 5df5bd9ce (the lab code base). The diff under review is uncommitted: /tmp/claude-1000/s/879824850687/scratchpad/u0_diff.patch (7 new Go test files + edits to docs/develop/go_lab_rebase_prompt.md).
- Purpose (plan §2 "Pre-merge pins (U0)" and §7 U0 in /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md): pins written on HEAD BEFORE merging upstream tag v1.1.0, so that a pin going red after the merge reveals a lost guard. They must live in new lab-only test files (none exists at the tag; checked) so the re-merge creates no conflict. No non-test code is changed.
- Pins: P-M1 (graph-delete permission, handler), P-M5 (locking read of knowledgebase before writes, same tx, upstream UpdateDataset + fork twin), P-M2b (addFileFromKB blocks on the folder row lock, MySQL integration, both implementations), P-L6b (lease loss on BatchUpdateDocumentMetadatas), P-M6c (InitDB --migrate path waits on the migrate lock, MySQL integration), plus a new M6 dataset-delete purge pin (an existing guard had no pin: removing forkGuard.Purge() left the whole package green).
- The lead re-ran all 7 pins green on HEAD (unit tier via docker/go-lab-test.sh, MySQL tier via docker/go-lab-mysql-it.sh) and independently ran the P-M2b service mutant (LockParentFolder removed) red. The implementer's full cell x mutant table with quoted results: /tmp/claude-1000/s/879824850687/scratchpad/u0_report.md. Mutant copies: /tmp/claude-1000/s/879824850687/scratchpad/mut/<name>/.
- The doc edits replace stale pin names with current ones (mapping with evidence: /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u0_stale_names.md) and fix three invariant sentences that the code contradicts (L18 audio, L28 TOC provenance, L33 bootstrap write failure); each was lead-verified against the cited code.
- CodeGraph indexes the main checkout /home/jo/rf/ragflow_go (same code as the worktree; only docs differ); the new test files exist only in the worktree.

QUESTIONS (answer each)
1. Does each pin bite on the guard it names, through an entry point that survives the merge? Name any mutant of the guarded production line that would leave the pin green (a surviving mutant), with file:line.
2. Can any pin pass for the wrong reason (vacuous assertion, a check that a fixture makes trivially true, a probe whose format mismatch passes instead of failing, flakiness from timing)?
3. Do the pins depend on anything the merge will predictably change (helpers in upstream-owned test files, signatures), such that they would fail to COMPILE instead of failing on the guard? List them; that is acceptable if loud, but say which.
4. Doc edits: is any replacement test name wrong, or any corrected sentence still contradicted by the code?

FINDING SHAPE: UNIT, VERDICT (valid finding / note), SEVERITY (High/Medium/Low), REASON, EVIDENCE (file:line), SCOPE (what a fix may touch). End with an overall verdict: SHIP, SHIP WITH CHANGES, or REVISE.
