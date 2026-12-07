# Explorer brief: upstream delta facts at `v1.1.0` (read-only)

## Hard facts (lead, verified 2026-12-07)

- Repository `/home/jo/rf/ragflow_go`, lab branch `spike/go-qdrant-rc1`. The lab code tree is that of `c53485ad1`;
  later commits on the branch change only `docs/`.
- The upstream tip is **`43ee1ef65`** (GA tag `v1.1.0`). Use that sha in every command. Do **not** use `origin/main`
  (it is stale, `f038ee3be`) or the tag name. `v1.0.0..43ee1ef65` holds 716 non-merge commits and no merge commit;
  the merge base of HEAD and `43ee1ef65` is exactly `v1.0.0` (`db1cd5929`).
- CodeGraph (`codegraph callers|callees|impact|node|query`) and Serena index the **lab tree only**. Read upstream with
  `git show <sha> --stat`, `git show <sha> -- <path>` and `git show 43ee1ef65:<path>`. Never check out, merge, fetch,
  or write anywhere except your own output file. Do not run tests, builds or containers.
- A shell hook may summarize long `git` output. If a diff or log looks summarized or truncated, run it again as
  `rtk proxy git …`, which prints the raw output.
- `both.txt` lists the 253 files that both the lab (tree diff `v1.0.0..HEAD`) and upstream (`v1.0.0..43ee1ef65`)
  changed. The batch TSV column `overlap` lists, per commit, the overlap files **within your unit**.
- Package read sets are computed in code (`map_units.py` `PACKAGES`); the TSV column `packages` gives them per
  row. You do NOT judge packages or verdicts; you report facts per commit.
- Lab-specific context: the fork-profile path (`internal/ingestion/forkrun/`, `forkindex/`, `visioncanonical/`,
  `forksettings/`, `service/chat_fork*.go`, `forkanswer/`, `forkquery/`, `vision_sidecar/`) is lab-only code that does
  not exist upstream. Fork-profile datasets parse through the Python sidecar; upstream-profile datasets use upstream
  Go. Refusals of fork-profile features sit in `vision_sidecar/canonical_plan.py:344-471` (`vision_admission`,
  `admission`) and Go `forkRefusals` (`internal/service/chat_fork.go:332`).
- Upstream moves after the 12-01 report that you will meet:
  - `internal/service/dataset_artifact_service.go` → `internal/service/datasetartifact/` (the lab still has the flat
    file);
  - `internal/progressstore/` → `internal/service/ingestprogress/` (`1b350c4c5`); both are upstream-only (added after
    `v1.0.0`; the lab has neither);
  - a new migration runner `internal/migration/` (`18b1637b0`, "Enforce database manual migration"). The lab runs
    schema changes through `--migrate` (`internal/dao/` migration code); say whether the runner changes that path.
- Example of `move-to-ee`: upstream `753c8f94e` (#22995) makes wiki page version history enterprise-only and deletes
  the Go file-commit code (`internal/service/file/file_commit.go`, its handler, DAO and entity).

## Your task

For every row of your batch TSV (one row = one commit restricted to your unit's files), read the commit's diff for the
files in your unit (`git show <sha> --stat`, then `git show <sha> -- <files>`; for a large commit read the stat and
the exported-symbol hunks). On the lab side, for every overlap file and every changed exported symbol, check whether
lab code calls or forks it (`codegraph callers <symbol>`; Grep for literals).

Append one JSON line per row to your output file, exactly these keys:

```
{"sha": "<short sha from the TSV>", "unit": "<unit>", "read": true|false,
 "symbols": ["<changed exported funcs/types/routes/columns/config keys, ≤12>"],
 "kind": "feature|fix|refactor|delete|move-to-ee|deps|config|schema",
 "lab_conflict": "none|textual|semantic|unknown",
 "replaces_lab_approach": "yes|no|unknown",
 "effect": "<≤300 chars: what changes for code the row's packages write or call; cite lab file:line when lab code is involved>"}
```

Definitions:
- `read`: false only if you could not read the diff; then explain in `effect`.
- `lab_conflict`: `textual` = the row's TSV `overlap` column is not empty (an overlap file **in your unit**; a merge
  must reconcile hunks). Files of the same commit outside your unit do not count. `semantic` = no overlap file in
  your unit, but upstream changes the behaviour, signature, schema or route of something lab code calls or forks
  (cite the lab caller); `none` = neither; `unknown` = you could not settle it (say why).
- `replaces_lab_approach`: `yes` when upstream implements, rewrites, deletes or moves-to-ee a capability the lab
  implemented or relies on (a lab twin, a lab fork path, a lab route or lab-pinned behaviour), so building on the
  lab's current code would be undone by the next merge. `no` otherwise. `unknown` if not settled.

Every sha of your batch exactly once. Write lines as you go (do not hold them until the end). Use the Grep/Glob/Read
tools and the `codegraph` CLI; do not run shell grep over large trees. End your reply with: rows written, rows with
`read:false` or any `unknown`, and the three rows you consider most consequential for a go-live package (sha + why).
