# Common brief: WP17 step 2 conflict-resolution proposals (read-only)

## Hard facts
- Lab repo main checkout: /home/jo/rf/ragflow_go, HEAD 5df5bd9ce (branch spike/go-qdrant-rc1). Upstream GA tag v1.1.0 = 43ee1ef65.
  Merge base = v1.0.0 = db1cd5929.
- Trial merge IN PROGRESS (do not commit, abort, add or edit anything there): worktree /home/jo/rf/ragflow_go-wp17,
  `git merge --no-commit --no-ff v1.1.0`. Conflicted files there carry `<<<<<<< HEAD` (lab) / `=======` / `>>>>>>> v1.1.0` markers.
  Per-file hunk counts: /tmp/claude-1000/s/451195747235/scratchpad/hunks.tsv (file, kind, hunks, lab_lines, tag_lines, lab_commits).
- Read sides with `/usr/bin/git -C /home/jo/rf/ragflow_go show HEAD:<path>`, `... show v1.1.0:<path>`, `... show db1cd5929:<path>`.
  Lab history of a file: `/usr/bin/git -C /home/jo/rf/ragflow_go log --oneline db1cd5929..HEAD -- <path>` (commit messages name RC ids
  and invariants L<n>). Upstream commits on a file: `log --oneline db1cd5929..v1.1.0 -- <path>`.
  Use /usr/bin/git and /usr/bin/grep: the `rtk` wrapper summarises output and hides evidence.
- CodeGraph indexes the MAIN checkout HEAD (`codegraph callers|callees|impact|explore <sym>` run in /home/jo/rf/ragflow_go); it does
  not see the tag. Serena is not needed.
- The lab's rebase invariants: /home/jo/rf/ragflow_go/docs/develop/go_lab_rebase_prompt.md, sections `## L<n> — title`
  (grep headings, read spans; do not load all 4604 lines).
- The step-1 audit: /home/jo/rf/ragflow_go/docs/develop/audits/upstream_delta_v110_20261207/REPORT.md (read "Must-keeps",
  "Merge themes", "Capabilities that leave CE", "Access and behaviour changes", "Other merge-critical facts" first).
- Repository rules (AGENTS.md digest): legacy is liability (no shims, no dual paths, converge on one implementation);
  enterprise code is NOT carried in this tree (only `//go:build !ee` stubs returning zero/error with a working call-site
  fallback); GORM never `Take(&x, id)` with a string id; shared schema changes go on both Go entity and sidecar Peewee
  sides with named `uniqueIndex:`; vision_sidecar/ is retained Python, Go is the single mutation applier for Go-owned docs.
- Lab goals: full fork parity + every upstream Go feature working on fork-profile (Qdrant) datasets; follow upstream
  mechanisms with the narrowest lab seam; a lab fix of an upstream defect survives unless upstream fixed the same defect.

## Provisional decisions (assumptions of the plan; mark rows that depend on one with D<n>)
- D1/D3/D7 capabilities leaving CE: keep a lab-owned copy only if the production fork has it or a fork feature calls it;
  otherwise take the tag's stub/removal and drop the lab commits on it. (Per-capability result pending; mark rows D1/D3/D7.)
- D2 model bits: upstream keeps ModelTypeScoring = 1<<8; the lab's ModelTypeVisionRerank moves to a free high bit (with a
  data migration of lab rows).
- D4: take upstream's NewDatabaseChecker in UpdateDataset; keep the dataset-row lock (must-keep 5).
- D6: keep lab redaction only if one central responder hunk does it; otherwise adopt upstream (pending).
- D8: adopt the tag's access model whole, web moved to upstream's request shapes.
- Must-keeps 1-5 in REPORT are binding.

## Output (write ONLY your output file, incrementally, one row per conflict hunk)
TSV-like markdown table per file, columns:
file | hunk # (marker order) | lab side: what and why (commit/RC/L<n>) | tag side: what and why (sha) |
RESOLUTION: take-tag | keep-lab | combine: <exact intent> | depends-on (D<n>/must-keep/none) | guard/pin at risk | confidence (read|inferred)
Then per file: "clean-merged but wrong" notes for this file if the auto-merged parts break a lab guard (e.g. a new
upstream writer that bypasses a lab lock/lease, a moved function whose lab hunk was silently dropped).
For deleted/renamed files (modify/delete): say where the tag moved the code and where each lab change must be re-seated.
Never propose code. State intent precisely enough that an implementer can execute it. Mark anything you could not read.
End with: per-file one-line summary, files whose resolution needs a decision, and open questions.
No Python/scripts/tests; no web search; no edits outside your output file.
