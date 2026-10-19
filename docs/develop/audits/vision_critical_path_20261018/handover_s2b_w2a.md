# Handover S2b: W2a step 0 (free stub run), then W2a paid, W2b, W2c (written 2026-10-19)

Start here in a new session. This continues S2; it does not replace `handover_s2_answer_mode.md` (its "Rules that
bit this project before" still apply). Read `coding-rules.md` (repo root), then this file, then in this directory:
`decisions.md` (D1-D12), `w2a_design.md` (the whole page), and `w0_design_v3.md` §0 (hard facts), §2.2-§2.6
(DB user, loader steps, S26/S27), §3 (frames), §6 (refusals), §7 (RC-21), §9 (shape table). Read the rest of
`w0_design_v3.md` progressively, by section, when a step needs it.

## State at handover

- Branch `spike/go-qdrant-rc1`, nothing pushed. S2 commits: `46364ee3c` (W0 v3) → `28bc1e05f` (r1) → `5c7d17704`
  (v3.1) → `b83cf44ad` (r2) → `306d79400` (v3.2) → `3bb8bee98` (v3.3, r3 folded in) → `7e75e63dc` (S27, D12) →
  `173576d98` (D11-D12 recorded, W2a step 0 added). `1f8aac9ae` = W2a design.
- **W0 v3.3 is final.** Three Codex rounds (TIER complex, cap extended once by D11). No further design review round
  unless the implementation contradicts the design; then write the change into `w0_design_v3.md` and say so.
- **W2a design** (`w2a_design.md`) is written but has **not had its own review**. First-shot rule: the measurement
  design is reviewed before harness code. Run one `codex-code-reviewer` round, TIER regular, on `w2a_design.md`
  (step 0 included) before writing the harness.
- **No chat model call has been made yet**, paid or stub. No `golab_answer` user exists yet.
- Lab containers (checked 2026-10-19): api/admin up 8 h, ingestor up 25 h, `ragflow-go-chat-stub-chat-stub-1` up,
  both answer egress forwarders up, `qdrant-go` and the stack up. Latest DB backup:
  `/home/jo/rf/ragflow-go-lab/backups/ragflow_go_20261018_pre_w1.sql.gz` (before W1, so take a new one).

## Next steps, in order

1. **Review `w2a_design.md`** (TIER regular, one round). Fold findings in as text.
2. **Lab change, then step 0 prerequisites:**
   - Check no ingestion task is RUNNING; back up the lab DB
     (`ragflow_go_20261019_pre_w2a.sql.gz` next to the W1 backup).
   - Create `golab_answer` with `GRANT SELECT ON ragflow_go.*` (`w0_design_v3.md` §2.2); its password goes in a
     secret file readable at `/run/secrets/answer-db-password` by the harness container only. Never print it.
3. **Step 0 harness (free):** a one-off container from the lab image, `/sidecar` mounted read-only, on the api's
   networks, running loader steps 1-9 (`w0_design_v3.md` §2.3) and the fork route copy in-process, with the dialog's
   chat model pointed at `chat-stub:18090` **in the harness only** (do not change the lab dialog row). Open item to
   settle first: the stub lives on its own internal network `ragflow-go-lab_chat-stub` (`docker/compose.chat-stub.yml`
   :5); the harness container must join it, and the stub needs scripted replies for grounding, Stage 2, faithfulness,
   answer shape and the follow-up planner (its ctl: `chat_stub.py ctl begin|end|state`).
   Recorders: Python stack of every `LLMBundle.async_chat` call, every SQL statement (recording wrapper, not a
   denial), every gateway request, `SideEffectDenied` / boundary events, RSS samples, wall time.
   Inputs: `w2a/cases.json` (10 production TCM first turns from dialog `7e44d1a3…` + follow-up `0a26cb0e…`, read
   read-only from production, frozen before the first run).
   Pass criteria: answer assembly end to end on all 11 turns (S30-S33), statement log inside §0.1's verdict table,
   the production 2026-10-05 extra call named by stack (or shown not to occur at lab HEAD; then say so), and the list
   of paid calls a real turn would make.
4. **Tell the operator the paid count and ask for approval** before step 1 of `w2a_design.md` (expected ≈ 360-400
   OpenRouter calls, 6-7 M tokens; stop on > 40 calls or > 600 s per turn, or any boundary event). Adjust the number
   from the step-0 call list first.
5. Paid W2a steps 1-3, evidence as `.txt` under `w2a/`.
6. W2b `canonical_answer.py` + `ANSWER.md` with tests in the lab image; W2c gateway shapes S26 + S27 (Go,
   `internal/forkquery`, next to `checkRetrieve` `shapes.go:763-782` and `checkPoints` :833). Each implementation
   brief: audit → review → implement, impact first, hard-facts block. Codex review TIER complex for W2b/W2c diffs.
7. End S2 with `handover_s3_go_chat_stream.md` in this directory.

## Open items carried

- Production's unexplained 6-12k-token call before grounding on 2026-10-05 (dialog `7e44d1a3`, between
  `kb_prompt selected` and the locality log at `dialog_service.py:1686`). Ruled out at production HEAD by CodeGraph:
  KG, TOC, reasoning, `rag_agent`, sufficiency judge, follow-up properties, `search.py`; `dialog_service.py` has no
  commits 09-27..10-15. Step 0's stack recorder settles it.
- Production pid 57 started 2026-10-08 17:09: production does not run the 10-15/10-16 fixes (`462a10720`,
  `6f5cfe3c6`, `750acf7cb`) nor the 401 narrowing `90ca91295`. Reported to the operator; not ours to deploy.
- Register: RC-21 lab fix lands with W2b (`w0_design_v3.md` §7); pre-existing `_hydrate_chunk_vectors` silent
  citation degradation on backend errors stays in `production_bug_register.md`, not in a fix loop.
- Lab data gap (§0.3): `llm` / `llm_factories` are empty in the lab; step 0's statement log decides whether rows
  must be copied.

## Standing constraints

- Production `/home/jo/rf/ragflow_p1` and its containers: read-only, every probe under `timeout`, never print a key.
- No push, deploy or restart without authorization; the lab stack is in scope (back up first).
- No graph building with a paid public LLM without explicit permission (D6). Chat answers for W2a are approved
  only after step 4's count is acknowledged.
- `python3 -B` always; no ingestion task RUNNING while sidecar files change; `rtk proxy` for raw `docker logs`.
