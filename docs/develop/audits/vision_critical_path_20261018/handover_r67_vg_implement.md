# Handover R67: implement the VG follow-up slice (D25, D27, `source_name`) (written 2026-11-05)

Supersedes R66 for the VG slice. The lab is still in its pre-P5 state (R66 header).

## Design
- **The design** is `artifact_enrichment/p5/vg_followup_design.md` v5. Precedence: §8 over §7 over §6 over §1-§3.
- **Reviews:** `review_vg_design_r1.md` to `_r4.md`. All four said NEEDS FIXES. r3 and r4 ran past the two-round cap
  because the operator authorised them.
- **§8 has not been reviewed.** Plan: the diff review of the implementation also checks the §8 changes against the
  code. **Ask the operator to confirm this before the code starts**; the alternative is a round 5.
- **Operator answers** are in §8 "Operator answers to §5":
  - no manual controls;
  - the sweep sits behind a flag, off by default;
  - first test: one re-parsed document, on a one-document throwaway dataset first, then one TCM document (16 h);
  - livelock accepted.

## Hard facts for every brief (open each brief with these)
- **Lab:**
  - Repo `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`.
  - Production fork `/home/jo/rf/ragflow_p1`: read-only, never imported or mounted.
  - `vision_sidecar/` is bind-mounted live into the lab app containers. Before changing its files in the main
    checkout, check that no ingestion task is RUNNING.
  - Lab Qdrant `qdrant-go` has no host port; reach it on its container IP. `localhost:6333` is production.
- **Verification commands:**
  - Go: `bash build.sh --test ./path/...`, then the binary's help for each changed mode.
  - Sidecar: always `python3 -B`. Run host pytest on named files only. Also run
    `pyright --project vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`,
    and the lab image's unittest suite.
- **Code lookup and impact analysis:**
  - CodeGraph CLI first. Serena `find_referencing_symbols` for method values and func fields, which CodeGraph misses
    (e.g. `prepareForkReparseFunc`, `startParseDocumentsFunc`).
  - Impact analysis is the first step of every brief.
- **Worktree:** create `/home/jo/rf/ragflow_go-vg` yourself (not `isolation: worktree`), then
  `codegraph init /home/jo/rf/ragflow_go-vg`.
- **Anchors** (verified this session):
  - `Guard.Purge` loops its targets (`purge.go:384-391`).
  - `GuardForkDocuments` (`purge.go:231`) and its callers: `connector.go:1259`, `document_parse.go:448`,
    `document_crud.go:287,344`, `fork_document_update.go:285`, `crud.go:506`; also `GuardDocumentsByID`
    (`file_delete.go:73,154`).
  - `DeleteDocuments` uses Warn-and-continue (`document_crud.go:261-266`).
  - `hold()` binds the wait and the hold to one context (`lease.go:62-96`).
  - `Runner.Run` purges only when the ledger has rows (`runner.go:293-301`).
  - `cleanupCtx` is 5 min (`crud.go:500`); `WriteTimeout` is 180 s (`server.go:447`).

## Steps
1. Get the operator's OK for the §8 review route (see Design).
2. **Unit plan.** Split the design into units: one job each, with its input, output and failure state. Expected units:
   - D27 detach primitive plus `PurgeDocument`;
   - purge lock and token at guard acquisition (§8);
   - due marker and build row;
   - gate and sweep (behind the flag);
   - sidecar `fork-vg.v1` mode and the stand-in lock;
   - gateway V9 rules;
   - `source_name`;
   - importer `assertNoLabWork`.
   Draw a dependency only where one unit reads another's output.
3. **Implement.** Use the `implementer` agent per unit, in the worktree, with the pins from §3, §6, §7 and §8
   (P1-P25 plus the added cells). Mutation-check each pin.
4. **Diff review.** Codex TIER complex, including the §8 check.
5. **Deploy** (the sweep flag stays off). Then run the §4 acceptance:
   - the CollectionLock hold is ≤ 1 h;
   - a timed-out Qdrant write does not land after the wipe's `verify 0`.
6. **Test with the flag on.** First the one-document throwaway dataset, then one TCM document. After that, P5 again
   from A0 (R66 "Next" item 2).

## Recorded gaps (do not reopen)
- **Clock skew (R3-1):** a completion stamped on a host whose clock is behind can be missed. The lab runs on one
  host.
- **Partial deletes:** a multi-document delete that fails for a reason other than a busy lock keeps the progress it
  made.
- **Dataset-delete budget:** dataset delete cleans up within a 5-min `cleanupCtx`.
- **Register entries:** RC-116 and RC-117.
- **Enumeration gaps:** N2, N4, N5.
