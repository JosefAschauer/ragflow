# Handover S2c: W2a paid steps 1-3, then W2b, the rc2 merge (D14), W2c (written 2026-10-20)

Start here in a new session. It continues `handover_s2b_w2a.md` (its "Standing constraints" and
`handover_s2_answer_mode.md`'s "Rules that bit this project before" still apply). Read `coding-rules.md` (repo root),
then this file, then in this directory: `decisions.md` (D1-D14), `w2a_design.md` (whole page), `w2a/step0_findings.md`
(runs 1 and 2), and `w0_design_v3.md` §0, §2.1-§2.6 when a step needs them.

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, all local, unpushed)

- **Step 0 passed** (run 2, 2026-10-20 11:11-11:32 UTC, main `14703a72f`; evidence `w2a/step0/`, run 1 in
  `w2a/step0_run1/`): 13/13 turns PASS, zero MISS, faithfulness OK on every turn, egress probes 341/341 before and
  after, no paid call. **Paid count a real run makes: 349 chat calls** (per turn 22-28: G1 batched grounding 20-25,
  Stage-2 1, faithfulness 1, `gen_json_validated` 0-1). In-process caps per turn: 40 calls, 60 HTTP attempts, 600 s;
  bound 520 calls / 780 attempts. Token estimate from the design: about 5-7 M (25 grounding calls at 15-21k + ~10k
  answer + small calls). Turn time 64-124 s in the stub run (grounding is instant there; paid turns add model time).
- **The operator has not yet approved the paid spend.** Ask with the count above before any OpenRouter call.
- Code merged in main: answer-mode first slice (`vision_sidecar/canonical_answer.py`), bootstrap mode `answer` with
  D13's symbol-map admission, harness `answer_stub.py` + `w2a_step0.py`, `docker/compose.w2a-step0.yml`
  (branch `lab/w2a-step0`: 1ff82cbb3, 241b143f5, 9ca17e303; reviews `w2a/review_step0_r1/_r2.md`, cap reached);
  PB-5 section-walk fix + F1 evaluator fix (branch `lab/section-prefetch`: 33383e32e, 7e598e8e7, 5ed4857c1; design
  `w2a/section_prefetch_design.md` v2.1, reviews r1/r2 + impl r1/r2, last SHIP). Post-deploy check 2026-10-20:
  retrieval smoke on music/Psychology/TCM HTTP 200 with chunks (8.4 / 7.3 / 13.2 s), api + ingestor logs clean.
- Lab: DB backup `ragflow-go-lab/backups/ragflow_go_20261019_pre_w2a.sql.gz`; `golab_answer` (SELECT only) with
  `config_go/secrets/answer-db-password`; D13/D13a: seven operator maps in `config_go/symbol_maps` (sha256 file
  beside), mounted ro in the api and the step-0 container (the api's query workers never read them; answer mode does).
- Register: PB-5 (production patch `w2a/pb5_production_patch.diff`, sha256 `849f8964…`, `git apply --check` OK on
  `ragflow_p1`), candidate "TCM forms no section groups"; RC-23 fixed earlier.

## Next steps, in order

1. **Operator approval of the paid spend** (349 calls, bounds above). Nothing paid before it.
2. **Paid variant spec** (not written yet): `docker/compose.w2a-paid.yml` = the step-0 spec plus network
   `ragflow-go-lab_answer-chat`, `extra_hosts` `openrouter.ai:172.31.250.10`, `openrouter.ai:443` in the worker's
   allow list, no stub rewrite and no stub process (header of `compose.w2a-step0.yml`), and the driver's paid mode
   with the same caps and recorders (response ids, HTTP attempts by default port, redirect hops counted). Small
   design → codex-code-reviewer (TIER complex: paid boundary) → implement → review.
3. **W2a step 1** (sinusitis_a alone): check the call count against step 0's 27 from response ids, then steps 2-3
   (12 turns). Evidence `.txt` under `w2a/`; scan for keys before committing. Stop on any boundary event; no blind
   retry.
4. **W2b**: `canonical_answer.py` frames/transport + `ANSWER.md`, RC-21 lab fix (W0 §7), pins.
5. **D14: merge upstream v1.0.0-rc2** (merge-over-replay, `rebase-invariant-verifier`, smoke + step 0 re-run) before
   any W2c/S3 Go work. rc2 touches no fork seam package or `vision_sidecar/`; it overlaps 94 of our changed files
   (incl. `internal/service/chat*.go`, `dataset/*`, `document/*`, `handler/*`, `router.go`, `dao/migration.go`) and
   deletes ~28k lines of upstream Python (check the lab imports none of it).
6. **W2c**: Go gateway shapes S26 + S27 in `internal/forkquery` (audit → review → implement; requests pinned from the
   real fork client, serialized in step 0's store log `w2a/step0/step0_store.txt`).
7. End S2 with `handover_s3_go_chat_stream.md`.

## Open items carried

- **F2b** TCM forms no section groups (register candidate): the walk runs on every turn and resolves nothing.
- Remaining section-step cost: 32-82 s of full-scan scrolls per turn (no payload index on `doc_id`/`page_num_int`
  in lab or production) — operator option, recorded in PB-5.
- **F3** which gate skips the 0-1 `gen_json_validated` call on 8 of 13 turns (`dialog_service.py:1720-1754`).
- **F4** 8 blocked `huggingface.co:443` attempts around the SPLADE load (run 1, turn 1); source not traced.
- **F5** the 2026-09-26 production baseline turns include dialog `844279ca…`, not only TCM `7e44d1a3…`; check that
  dialog's datasets/settings before comparing W2a's paid numbers to "27-28".
- Lab ingestor has no symbol-maps mount (ledger item; lab chunks so far built with vendored defaults).
- Test defect: `test_q1e_prod.py:518` starts a child Python without `-B` (leaves `harness/__pycache__`); delete after
  every run; register/fix candidate.
- 22 old host `.pyc` under `vision_sidecar/` (outside `vendor/`, 2026-10-08..19), not ours; left.
- Worktrees to remove when no longer needed: `/home/jo/rf/ragflow_go-w2a-step0`, `/home/jo/rf/ragflow_go-section-prefetch`
  (both merged). The harness-created worktree `ragflow_p1/.claude/worktrees/agent-aa64edb50b4698117` and its branch
  were removed 2026-10-20 with the operator's OK (clean; its commit `0dffaf920` stays on
  `backup/damaged-v0271-integration-20260902`). Never launch agents with `isolation: worktree` here (`ragflow_go`
  shares `ragflow_p1`'s git directory); create worktrees under `/home/jo/rf/` and brief the path.
- Carried from S2b: production runs none of the 10-15/10-16 fixes; `llm`/`llm_factories` empty in the lab (step 0's
  statement log raised no finding).
