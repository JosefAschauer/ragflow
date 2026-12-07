# P-RC267 U7 implementation record (2026-12-07)

Implements `u7_design.md` r1d on `prc267/go`, from tip `1b6a53308`, in three commits (§5 of the design). This record
grows with each commit. Nothing was deployed. No lab data was written, and the lab DB was not migrated.

## Commit 1: the C1 re-pin

### What changed

- `vision_sidecar/canonical_validate.py`: `ROUTE_FUNCTIONS[("api/apps/restful_apis/document_api.py",
  "update_document")]` is `ae97ba30765f26ed609baab72ff3a29b2d7c085d0e5f8474f707e61613204858` (was `9542bc59…`). The
  comment above the pin names the current reason (prod's RC-120 reorder, every hunk after `UpdateDocumentReq(**req)`)
  in place of the r36 note.

### Impact re-check

- `codegraph callers ROUTE_FUNCTIONS`: one reader, `check_routes` (`canonical_validate.py:176`).
- `git grep ROUTE_FUNCTIONS -- vision_sidecar`: also `test_canonical_validate.py:131,147,149` (the pin test and the
  repin probe) and the prose in `VALIDATE.md:24`. No delta against the design.
- `git grep 9542bc59`: only the pin itself in code; the other hits are audit prose (dated records, not changed).

### Gate

All runs in the lab image (`ragflow-go-lab-app:local`, `--volumes-from ragflow-go-app-ingestor-1 --user 0:1000
--network none`, `/lab-python/bin/python -B -m unittest -v test_canonical_validate`, `PYTHONDONTWRITEBYTECODE=1`) on a
`git archive` copy of `vision_sidecar` in the session scratchpad, mounted read-only at `/sidecar`; never the worktree.

| Tree | Result |
|---|---|
| Staged commit-1 tree (`git write-tree` = `f6f869e28`) | `Ran 31 tests`, `OK` (31 `ok` lines), rc 0 |
| Control: tip `1b6a53308` | `Ran 31 tests`, `FAILED (failures=1, errors=24)`, rc 1 |

`python3 -B vision_sidecar/vendor_tool.py verify` on the same copy: `"verified": true`, 1452 files (no vendored file
changed; `canonical_validate.py` is outside the manifest).
