ROLE: read-only reviewer of a merge PLAN (no code exists yet). You may not execute bash, sh, python or any script or `-c` snippet (a denied command ends your run with no output); reason from the source; mark behavioural claims as INFERRED. Do not use web search; every fact comes from the repository. Prefer your own file tools. Do NOT read any `.git` file.

HARD FACTS
- Lab repo /home/jo/rf/ragflow_go (Go + web + vision_sidecar). Code base 5df5bd9ce (later commits are docs only). Upstream GA tag v1.1.0 = 43ee1ef65; merge base v1.0.0 = db1cd5929. `git show v1.1.0:<path>` may fail in your sandbox; the trial-merge worktree below holds merged files.
- Trial merge in progress (read its files only): /home/jo/rf/ragflow_go-wp17 (`git merge --no-commit v1.1.0`; conflicted files carry <<<<<<< HEAD / ======= / >>>>>>> v1.1.0 markers).
- CodeGraph indexes the main checkout HEAD only, not the tag or the worktree.
- The plan under review: /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md. Its evidence: the inputs/ directory next to it (res_G1..G4 per-hunk tables, wp17s2_*.md checks, hunks.tsv, dropped_lines.tsv). Step-1 audit: docs/develop/audits/upstream_delta_v110_20261207/REPORT.md. Lab invariants: docs/develop/go_lab_rebase_prompt.md (`## L<n>` sections). Repo rules: AGENTS.md ("Enterprise stubs" section) and .claude/CLAUDE.md.
- §5 (locks and transactions) goes to a separate strong reviewer; you may flag §5 items but focus elsewhere.

QUESTIONS (answer each; then any other defect you find)
Q1. Does every §1 ruling follow from its cited evidence? Check at least D1 (vs AGENTS.md "Enterprise stubs"), D2, D7, D8, DX, DX-u, G1-a, G1-b, DB against the cited files/lines.
Q2. Coverage: does §3 + §4 cover all 117 conflict files (inputs/hunks.tsv) and every "clean-merged but wrong" item the five res_G*.md files list? Name any item in a res_G file that PLAN §3 overrides or §4 omits without saying so.
Q3. Are the §2 pins sufficient so that losing each must-keep (REPORT "Must-keeps" 1-5) or invariant on a conflict file turns a pin red? Name gaps.
Q4. Units (§7): is each unit's input/output/failure state concrete, are the dependencies right (e.g. U5/U6 ordering, U13 timing), and can an implementer execute U2-U7 inside one merge commit as written?
Q5. Anything in the plan that contradicts a lab invariant (go_lab_rebase_prompt.md) or REPORT, or a fact stated in §0 that is wrong.

OUTPUT: your final answer is the review (you cannot write files). Each finding: UNIT (plan section/row), VERDICT (High/Medium/Low), REASON, EVIDENCE (file:line), SCOPE (what a fix may touch). End with an overall verdict: APPROVE / APPROVE WITH CHANGES / REVISE.
