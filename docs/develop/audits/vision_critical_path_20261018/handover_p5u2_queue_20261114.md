# Handover — P5 U2 re-parse queue, forktest merge (2026-11-14 ~14:35Z)

## Live state
- Lab runs the adaptive-admission build `faa0727b1b326305` (deploy record 2d7f39999). Compose has `init: true`;
  live config has `fork_sidecar.child_sample_interval: 200ms`.
- Re-parse queue driver: `p5_u2_admission_runs/scripts/driver.sh`, pid 3307566 (setsid, survives session end).
  Queue: 99569ec4 → c804462f → a6b6a296 (Das Rote Buch). State in `p5_u2_admission_runs/status.txt`,
  verdicts in `verdicts.txt`, per-doc output in `r<N>_<doc8>/`.
- At handover: 99569ec4 PARSE, RUNNING 165 min, no verdict yet. Earlier pace ~213 s/range (old build ~341 s).
- The previous session's watcher shell dies with the session. Re-arm a bounded wait on `verdicts.txt` /
  `state STOPPED_RED|QUEUE_DONE` / driver pid gone (sleep 120 loop, 30 h cap).

## Per verdict
1. Read `result.json` and the gates in the doc's outdir; read the `fork admission:` counts (ADM_* in status).
2. Report to the operator. Commit the evidence (compress big raw files; `git check-ignore` first — hex names and
   *.log are ignored).
3. RED: find the cause before anything else (11-12 RED was a global host OOM: check `dmesg`/`free -g` first).

## Waiting for the lab to go idle (no ingestion_task CREATED/SCHEDULED/RUNNING/STOPPING, no task row 0≤progress<1
## except visual_graph_due)
- Merge `lab/forktest-net` (worktree /home/jo/rf/ragflow_go-forktest, tip 37682090b; sol round 2 SHIP, R2-1 gap
  recorded) into spike/go-qdrant-rc1 — it touches `vision_sidecar/harness`, which is bind-mounted live.
- Then update RC-135 lab lines in `production_bug_register.md` and the ledger (go_migration_execution.md
  ~:659-677) with the `--lab-services` results: round3 12/12; inv229 27/28 (RC-142); sse_liveness collection error
  (RC-142); cross_modal 43/44 (server.py not vendored); controls at 22bb643 identical. `git diff` the register
  before staging (the prod session edits it).

## Later
RC-134/RC-136 via an inv-231 closure update (per-file vendor tool); index-parallel C0 measurement then I1+ per the
v2.1 binding list; A-abstain steps 2-3; admission measurement M-B; rf-chat-go include_reference check.

## Rules that bite here
Fable only for hard plans/designs; implementation on Opus/Sonnet. Reviews sol, astra one narrow pass, max 2 rounds.
Host memory tight: no unbounded `docker logs`, `free -g` before fan-out. Ask before deploys/restarts.
Cross-session protocol (operator 11-14, `feedback_cross_session_protocol.md`): this lab session is the only writer
of the register; the prod session ("Ragflow Prod fixes") sends RC entries by message. Announce memory changes that
apply to both sessions by message. Edit memory files only with Edit/Write.
