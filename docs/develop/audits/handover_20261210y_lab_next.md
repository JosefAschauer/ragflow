# Handover 2026-12-10y (lab session): U8 merged; deploy next

This handover supersedes 10x. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-646**.

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - U8 merge: `337f6cf768` (`--no-ff` of `lab/u8-timeline`). Records commit: `b09edc623b` (PLAN U8 row, ledger
    checkpoint).
  - Register commits this session: `3cbc7a3fcb` (RC-645 + the diff review and its dispositions) and `f1958edcaa`
    (RC-645 prod owner update).
  - The merged tip's `internal` and `web` are byte-equal to `8bd929e686` (`git diff --stat 8bd929e686 HEAD --
    internal web` is empty).
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` (checked after the merge).
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **Lab app:** unchanged. Binary `ac3469b5…` (U7) in api, ingestor and admin; web `current` → `dist-a21c3efdb`.
  Rollback for U8 = this pair.

## Done this session

- **Diff review sol r1** (`audits/wp17_merge_plan_v110_20261207/review_u8diff_sol_r1.md` + `_dispositions.md`):
  APPROVE WITH CHANGES, with no code change.
  - F1 → **RC-645 (C)**: `use-x6-graph.ts:69` never clears the graph on empty data. Inherited from upstream
    `998096ce38^`, and prod has the same line. The lead checked the lab chain
    (`representation-content.tsx:90-97` keeps the renderer mounted). Prod acked and queued its fix behind RC-634.
  - F2: the ja keys are missing. Record only.
  - F3: closed. WM2 is red under tsc too (`res/tsc_wm2.txt`).
  - F4: `report_impl.md` amended (three more `KindToVariant` callers).
  - Gaps closed: the full jest was re-run on the committed tree, and its red set equals the 32 known
    (`res/web_jest_full_rerun.txt`). TSX callback sweep: direct uses only (`res/tsx_sweep.txt`). Evidence commit
    `f648b34732` (branch).
- **Verifier sol r1** (`inputs/u8/verify_u8_sol_r1.md`, with the lead's dispositions at the end): no code defect.
  - Two L108 FALSE rows fixed in `6c6446f1ef`: (a) legacy `structure` and untyped queue entries count under
    Timeline, as at `18a0b0b4f^`; (b) the `...Private*` spread wording.
  - Design §1 FALSE/HISTORY rows are recorded as errata only.
- **U9 pre-check:** the tree has no implementation behind the new preview slot. Every Go preview symbol is a `!ee`
  stub (`handler/stub.go`, `service/stub.go:450`, `task/stub.go`, `component/stub.go`, `chunker/stub.go`,
  `wiki/stub.go`). The web `PipelinePreview*` imports resolve `@/ee/` → `src/ee-stub` (vite.config.ts:101,
  tsconfig.json:24, jest.config.ts:23). So "keep the new design" has no restore source. The U9 choice is: restore the
  old dataflow debug path (`fc356f03d^`, which prod has) behind the new `RunAgent`/`IsIngestionCanvas` rejections, or
  record a deferred refusal. Take it to the advisor at U9 start.
- **Process disclosures:** `res/summary.txt` and the verify-file dispositions were appended with shell heredocs, not
  Edit/Write. The content is correct.

## Next, in order

1. **Deploy U8** (follow `reference_lab_go_binary_deploy`, the U7 path in the ledger):
   - Rebuild the binary from the merged tip, then re-check sha256, LLD and help for all four modes. Install with
     `.new` + rename and a backup; recreate api, ingestor and admin; no `--migrate`. Preflight first: 0 active
     `ingestion_task` rows.
   - Build the web bundle from the merged tip's archive on `deps-e0aeecf4`, then move `current`. Check that the
     served `index.html` equals the bundle's.
   - `inputs/u8/res/u8_probe.sh post-u8` (in the u8 worktree): expect builtins to list timeline, status `0`, and
     structure 500 the same as mindmap (RC-644).
   - Browser: the Timeline tab and card show (no runtime render, RC-644); 0 console errors.
   - Retrieval smoke over the 3 test datasets (music, Psychology, TCM) and the log scan for `byte drift|traceback|panic`.
   - Then the U8 DONE ledger checkpoint and the PLAN row (deploy and probes).
   - Then remove the `web/node_modules` symlink in `/home/jo/rf/ragflow_go-u8`, and leave the worktree in place unless
     it is no longer needed. The untracked `.serena/` there came from the review run; never stage it.
2. **U9:** the decision above (advisor), then the enumeration review of `inputs/u9/enum_facts.md` (not yet
   reviewed), then the design.
3. **Operator items still open:** the corner gold set (C4) and the E24 write-path design.
4. **Register:** RC-639, RC-640, RC-644 and RC-645 are C with no fix unit. Trace the other callers of the vendored
   `_store_get` (RC-641) by call path.
