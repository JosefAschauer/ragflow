# Lab handover 2026-12-06b → next lab session

Supersedes `handover_20261206_lab_next.md`. Its open items carry forward unless they are settled below.

## Done this session

### P-RC267 U3 (snapshot and stamps): closed on `prc267/go`

Worktree `/home/jo/rf/ragflow_go-prc267`. No deploy, no lab data, no push.

- **Design** `docs/develop/audits/prc267_go_plan_20261205/u3_design.md` (r2 plus §6 record):
  - sol design review: APPROVE WITH CHANGES, F1-F9 applied (`u3_sol_r1_findings.md`);
  - PLAN §7 has a "U3 design amendment" (`cfe7a8e6a`).
- **Commits:**
  - `cf11b6476`: the code, P1-P19, 46 mutants killed;
  - `d73d0b889`: the §3 read-error pins;
  - `582be5b0b`: the diff-review test fixes, 11 mutants killed;
  - `877b2617d`: the review record.
- **Verified by the lead:**
  - unit baseline: 168 `ok`;
  - all-tags compile: only RC-497 fails;
  - MySQL integration runs: green;
  - LLD 20.1.8 build in `build-u2adm/bin-prc267`, with every mode's help run.
- **Diff review r1:** sol and Neon (same turn, byte-identical brief `u3_diff_brief.md`, copied in the review files)
  both returned SHIP WITH FIXES, all test-only. Records: `u3_diff_sol_r1.md`, `u3_diff_neon_r1.md`.
- **Recorded gaps:**
  - P10 (G6 memory) is a struct-level check;
  - M1b is killed by the unreadable-verdict check, not by the chunk_ids compare.
- **The trial vendor** (`vision_sidecar/manifest.json` and the untracked rc267 golden) is still uncommitted on
  purpose. **Never stage it.**

### Register (main checkout, `spike/go-qdrant-rc1`)

RC-497 to RC-510 were registered from prod's C3-F5 relays (U4, U6, U5s, Phase A) plus the lab's own finds. Commits:
`bd11ab238`, `6dbf2d60b`, `4244eb97b`, `5169e7992`, `edbb53418`. Twin evidence is in
`docs/develop/audits/register_c3f5_u4_relay_20261206/` (`wiki_twin.md`, `u6_store_twin.md`, `u5s_storage_twin.md`).

| RC | Class | What |
|---|---|---|
| RC-497 | C | e2e test `NewEngine` arity |
| RC-498 | C | the enrichment GC loses the removed set on a vision error |
| RC-499 | C | the wiki page-history swallow; Go never deletes the history (a parity decision) |
| RC-500 | D | wiki reset marker orphans |
| RC-501 | C | the Infinity `get_table` swallow, with a Go twin |
| RC-502 | C | ES/OS ignore `_shards.failed`, with a Go twin |
| RC-503 | C, provisional | Qdrant offset paging; the upstream `ChunkStore.list` callers with `Offset > 0` are not listed |
| RC-504 | D | Azure SPN `obj_exist` is always False |
| RC-505 | D | the crypto storage fallback |
| RC-506 | D | the audit script's `filename=` argument |
| RC-507 | Python D; **Go twin A, provisional** | Go `ObjExist` reads any stat error as absent: upload overwrites another document's source, and the chunk image is replaced or removed |
| RC-508 | D | prod's placement probes; the Go twin is RC-507 |
| RC-509 | D | prod's post-chunking loaders keep `index_exist` |
| RC-510 | C, provisional | Go `documentMetadataExists` reads a lookup error as absent and skips the metadata lease check |

None of these entries got a sol review. The register's state tally is stale; it does not count RC-497 to RC-510.

## Next (lab)

1. **RC-507's Go half is A.** It needs a fix design before go-live:
   - a three-state existence probe (`ObjectExists`' `(bool, error)` shape already exists);
   - moving `document_upload.go:91,419` and `chunk.go:1962,2030,2062` to it;
   - a check of `document_artifact.go:153` and `document_parse.go:954`.

   Fix it as its own reviewed unit, separate from P-RC267. Decide its order against U4 by the critical path.
2. **P-RC267 U4 (boundary).**
   - **First** extend the trial vendor to the step-4 Python (the sidecar's `canonical_*` slots).
   - **Binding from U3:**
     - C1: the plan-request `vision_generation`, for the run and the backfill;
     - C4: the `forkTask` key plus the four goldens `go_vision_index_request.json`, `go_toc_index_request.json`,
       `go_parse_request_image.json` and `go_parse_request_extras.json`, plus the open-set check of the parse,
       admit, index and enrich task-dict readers;
     - G1: re-check that the vendored abstain export reads no generation.
   - Then U5, U6, U7 → U8, U9, U10, as in PLAN §3. U9 uses `Output.VisionGeneration *int32` (nil means no stamp).
3. **Provisional classes to settle:**
   - RC-503: list the live `ChunkStore.list` callers with `Offset > 0`;
   - RC-510: whether a lapsed writer can clobber a newer record.
4. **Unchanged:** R1 is blocked on prod's RC-417 merge. Prod's C3-F5 is unmerged and waits for the operator; its
   head was `275746b85`. The Phase 8 paid run needs the operator's OK.

## Facts and caveats

- **Neon (agy) in this repo** needs these MCP allow rules:
  - `mcp(codegraph/codegraph_explore)`;
  - the read-only `mcp(codebase-memory-mcp/<tool>)` set, namely list_projects, search_code, trace_path,
    detect_changes, get_architecture, get_code_snippet, get_graph_schema, index_status, query_graph and
    search_graph.

  Without them the run ends empty after about 30 s. The settings that worked are
  `/tmp/claude-1000/s/891691748320/scratchpad/neon_settings.json` (scratch). Its shell calls hit the sandbox reset;
  it falls back to file reads and MCP.
- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout.
- `TaskDAO.DeleteIngestionTasksByDocIDs` (test callers only) is still an unregistered deletion candidate.
