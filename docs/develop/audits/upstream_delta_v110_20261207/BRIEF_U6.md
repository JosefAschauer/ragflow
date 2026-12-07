# Explorer brief U6: open register rows vs upstream (read-only)

Hard facts: as in `BRIEF.md` (same directory; read its "Hard facts" section first). The register is
`docs/develop/production_bug_register.md`; row evidence is in `docs/develop/audits/register_triage_20261201/table.md`;
`register_paths.tsv` (this directory) lists each row's cited paths and the upstream commit count per path.

Rows (each one line of output):
- **Go-lab rows whose cited Go code changed upstream:** RC-68, RC-99, RC-100, RC-104, RC-122, RC-157, RC-181, RC-183,
  RC-331, RC-334, RC-339, RC-349. For RC-157 the lead already found `753c8f94e` deletes the caller
  (`internal/service/file/file_commit.go`); confirm and record.
- **Vendored rows whose path P-SYNC moves to Go** (class D today only because the Python syncer does not run):
  RC-199, RC-288, RC-322, RC-325, RC-341. Their Go counterpart is the syncer sink
  `internal/service/document/sync_document.go` (`ensureKBFolder`, `addFileFromKB`, around `:140,:170,:452,:456`) and
  connector cleanup. Question: does the same defect exist in the Go counterpart on the lab tree and on `origin/main`?
- **RC-140:** a vendored-not-run row; check whether upstream `e021c2eb4` (Mistral OCR PDF route,
  `pdf_vision_dispatch.go`) gives P-PARSERS a Go route for the same input, and whether the defect applies to it.

For each row: identify the defective symbol from the register entry, then `git log v1.0.0..origin/main -- <file>` and
`git show <sha> -- <file>` for the commits that touch it, and `git show origin/main:<file>` for its current form.

Output one JSON line per row to your output file:

```
{"id": "RC-…", "defect_symbol": "<file:symbol>", "upstream": "replaced|changed|untouched|N/A",
 "commits": ["<sha>"], "defect_on_origin_main": "yes|no|unknown", "go_counterpart_defect_lab": "yes|no|n/a|unknown",
 "d_candidate": "yes|no", "evidence": "<≤300 chars, file:line on lab and origin/main>", "note": "<≤200 chars>"}
```

`d_candidate: yes` only when origin/main removes the defective code or fixes it (the lab would get the fix or lose the
path at the next merge). It is a candidate only; the lead does not change the register in this item.
