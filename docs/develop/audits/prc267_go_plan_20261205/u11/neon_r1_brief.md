ROLE: read-only reviewer of a docs-only diff (records). TIER: regular. Do not edit any file. Prefer your own file tools (read_file) over shell commands; shell commands may fail in the sandbox.

HARD FACTS (verified by the lead this session):
- Repository /home/jo/rf/ragflow_go, branch spike/go-qdrant-rc1, HEAD 61e15f8f4. The diff under review is the file /tmp/claude-1000/s/916219301338/scratchpad/u11_diff.patch (a5beead36..61e15f8f4, docs only: production_bug_register.md, go_lab_rebase_prompt.md, go_migration_execution.md, audits/prc267_go_plan_20261205/PLAN.md, audits/prc267_go_plan_20261205/u11/README.md).
- The code it describes is the checked-out tree under internal/ and vision_sidecar/ (identical to the deployed commit dc7968e27; `git diff dc7968e27 HEAD -- internal vision_sidecar` is empty).
- Deployed 2026-12-07 as U12 (binary 52c0f452). Live checks: audits/prc267_go_plan_20261205/u11b/README.md and u11/README.md. Everything else is pinned only.
- CodeGraph is indexed for this directory (codegraph_explore MCP or `codegraph explore`).
- PLAN.md D8 says RC-333 takes a "schema read"; the U7 amendment C3 in PLAN §7 supersedes it (no schema read). Do not report that conflict again.

QUESTIONS (only these; do not review style or wording):
1. Status vs evidence: for every "DEPLOYED", "DONE in the lab", "Live:" or "Pinned only" claim the diff adds, is it backed by the record or code it cites? Flag any claim of a live check that the cited README does not show, and any "DONE" for an entry whose fix is not in the tree.
2. Writer list: the "Corrected writer list" under RC-267 (register) and the new L107 / amended L27, L31, L81 text (rebase prompt). Does each statement match the code in internal/ (for example internal/service/dataset/fork_vision_settings.go, fork_vision_converge.go, crud.go, internal/admin/user_delete.go, internal/ingestion/forkrun/purge.go, internal/forksettings/vision.go, internal/service/ingestion_task_service.go)? Flag statements the code contradicts, and stale text the amendments left in L27/L31/L81 that still describes removed behaviour (pre-commit store steps, empty-collection drop, sparse wipe, VisionCollectionState, DropDatasetVision).
3. New entries RC-555, RC-556, RC-557: does each cited file:line say what the entry says?

OUTPUT: a list of findings, each in this fixed shape:
UNIT: <register entry / rebase prompt L-entry / ledger / PLAN>
VERDICT: <valid problem | ok>
REASON: <one or two sentences>
EVIDENCE: <file:line or command output>
SCOPE: <what a fix may touch>
End with an overall verdict (SHIP / SHIP WITH CHANGES / REVISE) and a line "Impact checked:" naming the code you read.
