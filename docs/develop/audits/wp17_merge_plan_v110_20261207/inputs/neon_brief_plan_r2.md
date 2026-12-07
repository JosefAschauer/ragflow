ROLE: read-only reviewer, ROUND 2 (final round) of a merge PLAN. You may not execute bash, sh, python or any script or `-c` snippet (a denied command ends your run with no output); reason from the source; mark behavioural claims as INFERRED. Do not use web search; every fact comes from the repository. Prefer your own file tools. Do NOT read any `.git` file.

HARD FACTS
- Lab repo /home/jo/rf/ragflow_go. Code base 5df5bd9ce. Upstream tag v1.1.0 = 43ee1ef65, merge base db1cd5929. Trial merge (read files only): /home/jo/rf/ragflow_go-wp17. CodeGraph indexes the main checkout only.
- Plan r2: /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md. Your round-1 review: review_plan_neon_r1.md in the same directory; the strong reviewer's §5 pass: review_plan_astra_r1.md. §9 of the plan maps each r1 finding to its change. Evidence: inputs/ in the same directory.

TASK
1. For each r1 finding F1-F19 and astra A3a/A4/A5/A7/A8: RESOLVED / PARTLY / NOT RESOLVED, one line each, with the plan line that resolves it.
2. New defects introduced by r2 (contradictions between sections, rulings that conflict with an invariant or a cited file, units that cannot be executed as written). Only findings that would change what the implementer does; no wording nits.
Each new finding: UNIT, VERDICT (High/Medium/Low), REASON, EVIDENCE (file:line), SCOPE.
End with: APPROVE / APPROVE WITH CHANGES / REVISE. Your final answer is the review (you cannot write files).
