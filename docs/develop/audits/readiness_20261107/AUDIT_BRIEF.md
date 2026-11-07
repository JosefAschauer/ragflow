# Readiness audit brief (shared by A1-A5, 2026-11-07)

Goal: for each row of `docs/develop/fork_parity_inventory.md` in your assigned line range, decide whether the Go lab
(`/home/jo/rf/ragflow_go`, branch spike/go-qdrant-rc1, deployed lab = this tree) delivers the fork behaviour the row
describes, so the operator can replace production (`/home/jo/rf/ragflow_p1`, the Python fork) with the lab. There is
NO production data migration (operator 2026-11-07): rows only about converting prod data are N/A.

Status vocabulary (exactly one per row):
- DONE-VERIFIED: lab code exists AND there is evidence it works (a Go/sidecar test pinning it, a ledger acceptance
  line, or a recorded live run). Cite both.
- DONE-UNVERIFIED: lab code exists (Go port or vendored sidecar path wired into a lab runtime path), but no test or
  recorded run proves the behaviour.
- PARTIAL: some of the behaviour exists; name what is missing.
- REFUSED: the lab refuses it by name (e.g. "stage not admitted", ErrFork*, a refusal list in the ledger).
- MISSING: no lab implementation found.
- N/A: not needed for the lab to replace prod (upstream covers it equivalently, legacy route, prod-data-only, or the
  operator dropped it). Say why.

For every row not DONE-VERIFIED or N/A, give a SIZE: S (<0.5 day), M (0.5-2 days), L (2-5 days), XL (>5 days) of
focused agent work including review and tests, plus one line on what the work is.

Evidence rules: CodeGraph CLI first (`codegraph explore/node/callers` from /home/jo/rf/ragflow_go), grep for literals,
the ledger `docs/develop/go_migration_execution.md` (latest checkpoints near the top), the register
`docs/develop/production_bug_register.md`, `vision_sidecar/manifest.json` (vendored files) and the canonical modes
in `vision_sidecar/*.py`. Vendored fork code counts as delivered ONLY if a lab runtime path invokes it (a sidecar
mode called from Go). Cite file:line. Read-only: change nothing in code, lab containers, databases or production.

Output: write a markdown table to your assigned file with columns
`Row ref | Feature | Status | Evidence (file:line) | Size | Work if not done`, then a short tally by status and by
size at the end. No prose beyond one-line notes.
