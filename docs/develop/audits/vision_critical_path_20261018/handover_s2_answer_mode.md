# Handover S2: W0 v3 (under D6), W2a inventory, W2b answer mode (written 2026-10-19)

Start here in a new session. Read `coding-rules.md` (repo root), then this file, then `decisions.md` (D1-D6),
`plan_v2.md` and `w0_design_v2.md` with its review `review_w0_r2.md`, all in this directory.

## State at handover

- Branch `spike/go-qdrant-rc1`, nothing pushed. S1 commits: `8ef8c20be`, `f1e2ac356` (plan v2 + reviews),
  `9e253a1d9` (W0 v1), `b4f07436d` (W0 v2), `c73e771f6` (W0 r2), `a8647b9ff` (D6), `a5a878a0b` + `a64d9943a` (W1),
  `43b49c857` + `888096919` (W1 review r1 SHIP WITH FIXES, folded in; probes re-run PASS, 337 blocked).
- **Plan v2** reviewed twice (cap): ACCEPT WITH CHANGES folded in. Total 179-316 h.
- **W0 design v2** reviewed twice (cap): round 2 REWORK, 12 findings (`review_w0_r2.md`). Not accepted.
- **D6 (operator, 2026-10-19):** "Lookup should generally be allowed. The goal is to get lab to production. We can
  remove safeguards therefore. The only safeguard, which I also use in prod, is that I don't want you to start graph
  building with a public LLM that costs money without my explicit permission." The main agent's reading is recorded
  in `decisions.md`; confirm it with the operator if anything below depends on a different reading.
- **W1 deployed and verified** (`w1/w1_evidence.md`): standing `answer-chat-egress` (openrouter.ai:443) and
  `answer-rerank-egress` (jina-reranker-m0:8000), `extra_hosts` on the api, keys at `/run/secrets/chat-model-api-key`
  and `/run/secrets/rerank-model-api-key` (api only), production's chat and rerank model rows plus the TCM dialog
  `7e44d1a3…` in the lab DB (ids kept), `query.endpoints` += `jina-reranker-m0:8000`, L14 Q2/Q3 amendment. Probes
  PASS; reranked TCM retrieval works through the forwarder. **No chat model call has been made yet.**
- Lab: api/admin recreated 2026-10-19 06:08 UTC, ingestor untouched; no ingestion task running (112 COMPLETED /
  8 FAILED / 2 STOPPED). Backups: `/home/jo/rf/ragflow-go-lab/backups/ragflow_go_20261018_pre_w1.sql.gz`,
  `service_conf.go-lab.yaml.20261019_pre_w1`.
- Operator answers (`decisions.md` D7-D10): OpenRouter spend limit set by the operator in OpenRouter (enough); RC-21
  keep the fallback and make it visible (D8); D6 reading assumed right; the review cap restarts for W0 v3.
- RC-19 parked (register); detector branch `rc19/detector`.

## S2 scope, in order

1. **W0 v3 under D6.** Rewrite the answer-path design around running the fork's code as production does, instead of
   frame-backed adapters:
   - the answer worker may read the lab MySQL through the fork's own ORM (its model resolution, `ConversationService`,
     `get_field_map`, tenant lookups), which removes v2 findings #1 (denied 3-part `llm_id` lookup) and most of the
     catalogue / adapter machinery; decide how the worker gets DB credentials (stdin, like the Q1-e harness, or a
     secret file) and whether its session is read-only (not required by D6; Go stays the only writer of
     conversation rows);
   - decide which v2 safeguards stay. The RFC :29 terminal recheck and cited-scope check (v2 findings #2, #3) are
     lab-only (production has none); under D6 they can be dropped or reduced to Go's existing ownership checks.
     Record the decision as an RFC amendment line;
   - RC-21 visibility (D8): the worker reports a rerank fallback (query and answer modes) and Go logs it at WARNING
     and marks the response; pin with the stopped-forwarder fault; register entry gets the lab fix;
   - still needed regardless of D6 (they are about fidelity, not safety): the persist rule by mode and error path
     (#7), forwarding the raw request body before the handler mutates it (#8), `question` vs `messages` (#4),
     store + `pass_all_history_messages` (#5), the channel refusal before `GetOrCreateForChannel` (#6), no-store
     follow-ups and `prior_reference` (#9), deadline wording (#10), reload rule (#11), skipped route lines (#12);
   - keep from v2: route table (§4.2), shadow-conversation `structure_answer` in the worker (§3.3), fork-only envelope
     loop (§5.1), `buildConfig` endpoint policy for https chat/grounder (§4.4), additive `Pool.Stream` (§4.5),
     refusal list (§6), L35 and L30 drafts (§8, adjust to v3).
   - Review: `codex-code-reviewer`, TIER complex, hard-facts block listing D6-D10 and the W1 state; the two-round cap
     restarts for v3 (D10).
2. **W2a read inventory** (needs W1, done): run vendored `async_chat` in the lab image on about 10 recorded TCM
   questions with an instrumented recorder; measure answer-worker RSS and turn time; read production TCM turn
   latency read-only from production logs. **This makes paid OpenRouter calls** (chat, grounding with 6 parallel
   batches, `answer_faithfulness_check` true); chat answers are approved by the TCM model decision, graph building is
   not (D6). Tell the operator the expected call count before the first run.
3. **W2b `canonical_answer.py` + `ANSWER.md`** with tests in the lab image (sidecar is live-mounted: no ingestion
   task running while its files change).
4. End S2 with `handover_s3_go_chat_stream.md` in this directory.

## Rules that bit this project before

- Impact first (CodeGraph; Serena is gopls-only); hard-facts block opens every brief; every reviewer report opens
  with "## Impact checked".
- `vision_sidecar` is live-mounted; `python3 -B` always (bytecode in `vendor/` = byte drift).
- `docker logs` output is summarized by RTK: use `rtk proxy docker logs …` for raw lines.
- The app containers have a read-only rootfs: `docker cp` into them fails; feed scripts on stdin.
- `*.log` is gitignored: retain evidence as `.txt`.
- Every lab fix goes into `docs/develop/production_bug_register.md` with its production fix, same commit series.
- Production: read-only only, every probe under `timeout`; never print a key (compare in memory).
