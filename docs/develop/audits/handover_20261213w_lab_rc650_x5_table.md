# Handover 2026-12-13w (lab session): 13v dispositions closed; X5 cell table written, Terra r1 folded

This replaces 13v. The next free register number is **RC-724** (none added in 13w). The 12c rules still apply:
scripted steps; `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13w: day 1, ok);
Sonnet for coding agents; Terra for round-1 reviews (`model: gpt-6.1-terra` in the codex-code-reviewer brief); round-2
reviews go to Neon (memory `feedback_neon_default_reviewer.md`).

## State

| Unit | Where | State |
|---|---|---|
| 13v dispositions | `rc650_x5_concurrent_writers_20261213.md`, lead note 13w (top) | **closed** `63bacd4942`. R-7 → RC-123 leg (c) (note added there). C-2 batch metadata matches prod (prod locks per document, `doc_metadata_service.py:1523`). RC-723 narrowed to the redelivery leg: prod deletes the metadata on both no-clear restart routes too (FAIL/CANCEL settle purge; `/documents/parse` wipe). Corrected `6139408cee`: `IngestDocuments` restarts only CREATED/FAILED/STOPPED tasks. The run-start purge reaches source rows only (router) |
| X5 cell table | `audits/rc650_x5_cell_table.md` | **written `6139408cee`, Terra r1 folded `64ae1983f3`** (`rc650_x5_cell_table_review_terra_r1.md`: REJECT with four targeted edits; all 8 findings lead-verified). Key rulings: K2 (keep only compile-kwd rows from `Invoke`: it returns the sources too; no `wiki_incremental`; no one-state check), K3 (`lang` = dataset language), K4+K10 (**attempt-scoped discard** from a per-task attempt record staged in the Ingestor: a removed COMPLETED task row lets a run start without the clear, so the snapshot can hold published rows), K6 (free reconcile takes the version; fork passes 0), K8 (RC-718 mode mapping), C4 (fence on the lease handle, not the per-task child; test-swappable discarder var), merge order **X3 after X5 and X7** |
| X5 anchors | `scripted_steps_20261212/rc650x5_anchors.txt` | 43 anchors, all matching at `6139408cee` (checked by loop; not yet via `wt_setup.sh`). Two cite lines that changed after the fold were not anchored |
| X5 brief + gate | not started | next |
| X2b | not started | as 13t |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X5 **and X7** (13w) |

## Next

1. **Round-2 review of the table fold** (Neon, one narrow pass): K4/K10 attempt record (completeness at every clear
   site, incl. the DONE publish drop and A1a/A1b/A2 drops), C4's lease-handle fence (read `leaseForkRun`
   `ingestion_service.go:667` and name the handle), F4/F5. That is the cap: after round 2, record the remaining risk.
2. Then the X5 brief and `x5_gate.sh` (template `x4_gate.sh` + `x9_gate.sh`'s whole-package runs). Packages: unit
   `ingestion/task`, `ingestion/service`, `component/knowledge_compiler`, `engine` (inventory pin); integration (qdrant-go)
   `ingestion/task` only (the service package has no Qdrant harness, and `engine.InstallForIntegration` is
   integration-tagged, hence the discarder var). The X5 diff review is complex tier.
3. Open table items for the brief: the embedder for a fork dataset's `embd_id` (§2.14 #8); whether compiled ids are
   deterministic (residual (c) wording); nav rows never emitted by the component (INFERRED).
4. X2b in parallel. Optional runtime checks of RC-720/RC-722 (13v Next 1) still open.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged; Terra did not activate Serena).
  `AGENTS.md` holds the operator's change and stays unstaged.
- Worktrees removable as 13t: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x4`, `-rc650x9`,
  `/home/jo/rf/ragflow_go-rc710`; `-rc650x3` waits.
- Lead lessons 13w: a "no path reaches X" premise must enumerate the ways the gating row itself can disappear (Terra's
  F-1 was a task-row delete; the lead checked only the start routes). The advisor caught that the dirty path is
  wiki-only (`len(states) != 1`, wiki-row filter) before the table copied it. `context.Cause` on a per-task child
  after a user stop hides a later lease loss (F-2).
- Trial numbers 13w: lead about 95 turns, one advisor call, one Terra review (36 tool calls, 6.4 min, 8 findings, all
  valid; F-1 was the reviewer agent's own finding, not Codex's).
