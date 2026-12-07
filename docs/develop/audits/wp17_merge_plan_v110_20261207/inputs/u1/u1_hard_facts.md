# U1 hard facts (lead-verified 2026-12-07, this session)

- Role: READ-ONLY fact checker. You change no file except your own report file named in your brief.
- Main checkout: `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`. Lab code = `5df5bd9ce` ("HEAD" below; later commits are docs only).
- Upstream tag `v1.1.0` = `43ee1ef65`; merge base `v1.0.0` = `db1cd5929`.
- Trial merge: worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, `git merge --no-commit --no-ff v1.1.0` IN PROGRESS, uncommitted. 117 conflicted paths still hold conflict markers (`git -C /home/jo/rf/ragflow_go-wp17 diff --name-only --diff-filter=U`). They do not parse: read them raw. NEVER change git state there (no add, checkout, stash, merge --abort, commit), never run `build.sh`, tests or `go` there.
- Three trees, three line-number spaces. Every citation carries its ref:
  - `v1.1.0:path:line` for facts at the tag (`/usr/bin/git -C /home/jo/rf/ragflow_go show v1.1.0:path`, `git grep -n ... v1.1.0 -- path`);
  - `HEAD:path:line` for the lab (`git show 5df5bd9ce:path` or the main checkout files);
  - `wt:path:line` for the merged worktree file (clean-merged files reflect the merged result).
- CodeGraph (`codegraph explore|node|callers|callees|impact`, run in `/home/jo/rf/ragflow_go`) indexes the lab HEAD code, not the tag. Serena (gopls) is the LSP for callbacks/method values. For the tag use git show / git grep.
- Use `/usr/bin/git` and `/usr/bin/grep` for evidence: the `rtk` wrapper summarises plain `git`/`grep` output.
- Plan: `docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md` (§1 rulings, §4 C-rows). Evidence files: same dir `inputs/` (`res_G1.md`, `res_G2a.md`, `res_G2b.md`, `res_G3.md`, `res_G4.md`, `wp17s2_access.md`, `wp17s2_residual.md`, `wp17s2_capabilities.md`, `dropped_lines.tsv`, `dropped_lines.py`). Upstream delta audit: `docs/develop/audits/upstream_delta_v110_20261207/REPORT.md`.
- Lab invariants doc: `docs/develop/go_lab_rebase_prompt.md` (L-sections, e.g. L29 access, L34 chunk-method vocabulary).
- Lab app: `docker/compose.go-app.yml`, containers `api`, `ingestor`, `admin` (no syncer container). Do NOT touch containers; the lead runs any live probe.
- Questions are neutral: answer what the code does, with the line. If you cannot settle an item, say UNSETTLED and name what is unread. Do not guess.

## Answer shape (one block per item, written incrementally to your report file as you finish each)

```
ITEM: <id>
ANSWER: <one or two sentences>
EVIDENCE: <ref:path:line> ... (quote the decisive line(s), short)
METHOD: code-read | git-grep count | static count
FLIPS: <ruling id or C-row it changes, and how> | none
UNREAD: <what you did not read that could change the answer> | none
```
End the report with `IMPACT CHECKED:` listing the CodeGraph/Serena queries you ran.
