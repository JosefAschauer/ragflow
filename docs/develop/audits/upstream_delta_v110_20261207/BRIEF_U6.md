# Explorer brief U6: register rows vs upstream `43ee1ef65` (read-only)

Hard facts: as in `BRIEF.md` (same directory; read its "Hard facts" section first). Upstream tip `43ee1ef65`, never
`origin/main`. The register is `docs/develop/production_bug_register.md`; entries start with `- **RC-NNN (`. 12-01
row evidence is in `docs/develop/audits/register_triage_20261201/table.md` and the 12-01 answers in
`docs/develop/audits/upstream_delta_20261201/u6_register.jsonl` (a baseline: re-check every claim at `43ee1ef65`).

Rows: `register_paths.tsv` (this directory) lists every U6 row with its cited paths, their presence on lab `HEAD`,
`v1.0.0` and `43ee1ef65`, and the upstream commit count `v1.0.0..43ee1ef65` per path (`n/a` for `vision_sidecar/`,
which upstream does not carry). The row set (lead, 2026-12-07): the 39 rows of the 12-01 report, whatever their
class now; every open row (A/B/C) registered after 12-01 that cites a Go path; and RC-555. Your batch is named in your
prompt.

Questions carried from 12-01, re-asked at the tag:
- **RC-68:** `internal/dao/sync_task.go` is identical on lab `HEAD` and the tag. Check the rest of its path:
  `internal/service/document/sync_document.go`, `internal/dao/connector.go`, `internal/server/syncer/server.go`
  (the last two are new trial-merge conflicts).
- **RC-157:** DONE in the lab (2026-12-01). Record what `753c8f94e` did to its caller; no further work.
- **Vendored rows whose path P-SYNC moves to Go** (RC-199, RC-288, RC-322, RC-325, RC-341; class D today because the
  Python syncer does not run): does the same defect exist in the Go counterpart, the syncer sink
  `internal/service/document/sync_document.go` (`ensureKBFolder`, `addFileFromKB`) and connector cleanup, on the lab
  tree and at `43ee1ef65`?
- **RC-140:** does upstream's Mistral OCR PDF route (`e021c2eb4`, `pdf_vision_dispatch.go`) give P-PARSERS a Go route
  for the same input, and does the defect apply to it?
- **RC-555:** confirm that `05c239a8c` (#22506, `dialog.top_k` type) is in `43ee1ef65` and fixes the entry's defect.

For each row: identify the defective symbol from the register entry. If every Go path of the row has upstream count
0 and the row is not named above, record `upstream: untouched` after checking the symbol's file at the tag
(`git show 43ee1ef65:<file>`) still holds the defect. Otherwise run `git log --no-merges --abbrev=9
v1.0.0..43ee1ef65 -- <file>`, read `git show <sha> -- <file>` for the commits that touch the symbol, and
`git show 43ee1ef65:<file>` for its form at the tag.

Output one JSON line per row (append as you go) to your output file:

```
{"id": "RC-…", "defect_symbol": "<file:symbol>", "upstream": "replaced|changed|untouched|N/A",
 "commits": ["<sha>"], "defect_at_tag": "yes|no|unknown", "go_counterpart_defect_lab": "yes|no|n/a|unknown",
 "d_candidate": "yes|no", "evidence": "<≤300 chars, file:line on lab and at 43ee1ef65>", "note": "<≤200 chars>"}
```

`d_candidate: yes` only when `43ee1ef65` removes the defective code or fixes it (the lab would get the fix or lose
the path at the merge). It is a candidate only; nobody changes the register in this unit. A row you cannot settle:
`defect_at_tag: unknown` and say in `note` what is missing. End your reply with rows written, the `d_candidate: yes`
rows, and every `unknown`.
