# Handover S2d: W2a closed (with RC-24/25/26), then W2b, the rc2 merge (D14), W2c (written 2026-10-22)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and MEMORY index. Then this file. Then, in this directory:
`decisions.md` (D1-D19), `handover_s2c_w2a_paid.md` (§Next steps 4-7 and §Open items, still valid), and
`w2a/paid/step1_findings.md` (the W2a narrative).

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, all local, unpushed)

- **W2a closed.** All 13 planned paid turns passed across the runs:
  - step 1 run 3;
  - steps 2-3: 7 PASS before qi_blood_stagnation hit the cap;
  - step23c: the remaining 5 PASS after RC-24.
  - Then the RC-25 control (4 PASS) and the RC-26 live check (answer OK; harness FAIL only from transient provider
    429/400, retried OK).
  - Spend about 10.85 M of the 15 M W2a budget (D17a).
  - Evidence and key scans are under `w2a/paid/`.
- **Three production defects found by W2a, fixed in the lab, merged, in the register with production fix steps:**
  - **RC-24:** grounding requests had no timeout. Fix: `vision_grounding_request_timeout_seconds`, default 600 s. Merge
    `2055e2396`. Design `w2a/paid/grounding_timeout_design.md`.
  - **RC-25:** grounding misattributed and duplicated evidence across batches. Cause: a shared locator, and text-only
    regions valid in every batch. Fix: per-region locator and valid sets, text-only chunks grounded per region, an
    index-grouped merge. Merge `6a7a2663f`. Audit `w2a/paid/grounding_dup_audit.md`; design `grounding_dup_design.md`.
    Result (`rc25_control_results.md`):
    - misattributed blocks 85-186 → 0-3 per turn;
    - tokens per turn 3-4× lower;
    - turns 2-3× faster.
  - **RC-26:** the dialog's presence/frequency penalties (0.5/0.5, the GUI preset "Precise") caused word-salad answers
    and suppressed citations. Fix: requests that cite, and grounding, never send them; the removal is logged. Merge
    `0cb7f9192`. Evidence `answer_degeneration_audit.md` and `answer_degeneration_experiment.md`: the replay gave 187
    well-formed + 29 malformed citations at 0.5/0.5, and 545 well-formed + 0 malformed at 0/0.
  - Production needs all three applied **as hunks** by another session (register entries RC-24/25/26). Plus the
    operator sets production TCM dialog penalties to 0/0.
- **Lab settings changed:**
  - D18: W2a per-turn caps 100 calls / 150 attempts. RC-25 adds one grounding call per text-only chunk (about 40-55
    calls per TCM turn).
  - D19: lab TCM dialog penalties 0/0. The backup is in `ragflow-go-lab/backups/`;
    `docker/config_go/tcm-models.staged.json` stays the frozen production snapshot.
- **Harness:**
  - `vision_sidecar/harness/w2a_step0.py` now records completion text and `finish_reason`.
  - It charges cancelled calls an estimate.
  - `--non-stream ""` runs stream turns only.
- Verified after each merge: vendor verify, retrieval smoke on the 3 datasets (30 chunks each), and an api/ingestor
  log scan (clean).

## Next steps, in order (unchanged from S2c §4-7)

1. **W2b**: `canonical_answer.py` frames/transport + `ANSWER.md`, the RC-21 lab fix (W0 §7), pins. The answer path
   now includes RC-24/25/26. W2b's pins must not undo them: they are lab_change entries in
   `vision_sidecar/manifest.json`.
2. **D14: merge upstream v1.0.0-rc2** (merge-over-replay, `rebase-invariant-verifier`, smoke + step 0 re-run), before
   any W2c/S3 Go work.
3. **W2c**: Go gateway shapes S26 + S27 in `internal/forkquery`. Order: audit → review → implement.
4. End S2 with `handover_s3_go_chat_stream.md`.

## Open items (new in S2c/S2d; see the register for the full text)

- **RC-26 follow-ups:**
  - GUI help text on the penalty sliders and the presets, in both webs.
  - Agent components that cite under their own penalties.
  - Search defaults that inject 0.7/0.4 when disabled (a silent substitution).
  - `LiteLLMBase.async_chat_with_tools` has no terminal short-circuit.
  - The dead stream iterator in `async_chat`.
  - Go `openai_chat.go` penalties are untraced.
  - A suppressed-stream answer is yielded without `final: True`.
- **RC-25 remaining risk:**
  - same-page relabelling;
  - cross-attribution inside multi-region batches;
  - doubled evidence for a moved EXPLICIT block.
  - Template line 1 still says "images" in text-only calls: 1 refusal in 183 calls, harmless.
  - Pre-existing budget quirks: `image_eligible_chunk_count`, and the post-trim reformat.
- **RC-24 note:** a cancelled call leaves its Langfuse span open (pre-existing).
- **Pre-existing harness/test finding:** asyncio's selector transport swallows audit-hook denials
  (`step1_findings.md`).
- The S2c open items (F2b, F3, F4, F5, the symbol-maps mount, `test_q1e_prod.py:518` without `-B`, old `.pyc`) are
  unchanged.
- **Worktrees** (all merged, removable): `/home/jo/rf/ragflow_go-{w2a-step0,section-prefetch,w2a-paid,audit-sendmsg,
  w2a-budget,w2a-record,grounding-timeout,grounding-per-region,answer-penalties}`. Untracked `.serena/` and
  `.codegraph/` live in them. The stray NLTK directory from 2026-10-20 is in the old session's scratchpad (not in the
  repo).

## Rules that bit in this phase

- Never `pytest` the whole `vision_sidecar/` on the host (NLTK into vendor kills workers); always `python3 -B`.
- Key-scan evidence **before** committing. The key is read from the lab DB into a shell variable and compared by
  fragment; it is never printed. Scripts that need it read it from stdin.
- Production read-only; the lab DB is writable with a backup first. Paid runs need an operator OK and a budget.
- Review cap 2 rounds. Register entries carry production fix steps "as hunks": production files moved past
  `fork_sha256`.
