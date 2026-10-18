# Handover S1: W0 design + W1 egress and live models (written 2026-10-18)

Start here in a new session. Read `coding-rules.md` (repo root), then this file, then `plan_v1.md` and
`decisions.md` in this directory.

## State
- Branch `spike/go-qdrant-rc1`, nothing pushed, nothing deployed since the 2026-10-17 remedy-B deploy.
- Plan: `plan_v1.md` (48e99db7b). Planning agent output, checked by the main agent on these points:
  - rerank egress exists only under the `q1e` profile (`docker/compose.go-egress.yml:166`); the lab conf
    `fork_sidecar.query.endpoints: ["model-egress:18080"]` (`/home/jo/rf/config_go/service_conf.go-lab.yaml:87`);
  - `docker/compose.go-app.yml` publishes no ports and has no web service;
  - Go has no `POST /api/v1/chats/:chat_id/completions` (router.go:328-344); rf-chat calls it
    (`/home/jo/rf/rf-chat/rf_chat/web/app.py:487`);
  - fork chat refusal: `ErrForkChat` (internal/dao/fork_profile.go:383-385), wired in `NewChatPipelineService`.
- **plan_v1 has NOT been reviewed.** Decisions D1-D5 are in `decisions.md`; D1 = both UIs (adds W6 f3b).
- RC-19 parked: detector branch `rc19/detector` (68df33914); worktree `/home/jo/rf/ragflow_go_rc19_detector`.
  Resume steps are in the register.
- Lab at handover:
  - containers `ragflow-go-app-{api,admin,ingestor}-1` up;
  - no active ingestion task (112 COMPLETED / 8 FAILED / 2 STOPPED);
  - one query, admit and validate worker each;
  - chat model is the stub.

## Production TCM models (read-only SELECTs 2026-10-18; re-read before copying)
- Dialog `7e44d1a33d9411f1b9f73b0066ccd637` "TCM".
- Chat and grounding: `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible`. tenant_model
  `2c389cc2a7a111f19b903bcfa63b3c9b`; instance extra `{"base_url": "https://openrouter.ai/api/v1"}`; model extra
  `{"max_tokens": 262144, "is_tools": false}`.
- Rerank: `jinaai/jina-reranker-m0@default@VLLM`, tenant_model `2c38846ca7a111f19b903bcfa63b3c9b`, base_url
  `http://jina-reranker-m0:8000`.
- Tables: `tenant_model`, `tenant_model_instance` (api_key, extra), `tenant_model_provider`. Never print the key.
- llm_setting and prompt_config: see the plan's hard facts, or re-SELECT
  `dialog.llm_setting, dialog.prompt_config`.

## S1 scope, in order
1. Review plan_v1 plus decisions.md with `codex-code-reviewer`, TIER complex. Fold the findings in as plan_v2.
   Re-review is capped at 2 rounds.
2. W0 design: the `fork-answer.v1` / `ANSWER.md` contract, the Go seam, the persistence rule, the refusal list, the
   egress topology, and the L-invariant text (the L14 amendment for the two standing routes, always on per D2; a new
   L entry for Q2; the L30 sentence about the fork_profile_chat refusal). Shape table. Review (complex, cap 2).
3. W1:
   - the standing api egress (TLS forwarder to openrouter.ai :443, rerank forwarder to jina-reranker-m0 :8000);
   - `extra_hosts` on the api;
   - the chat key mounted at `/run/secrets/chat-model-api-key`;
   - Go https allowance for the chat host only;
   - the lab model instance and TCM-equivalent dialog (back up the lab DB first);
   - the L14 probes from the api container, all reachable and blocked destinations;
   - a post-deploy smoke plus a log scan.
4. End S1 by writing `handover_s2_answer_mode.md` in this directory and telling the operator.

## Rules that bit this project before
- Impact first (CodeGraph; Serena is gopls-only). The hard-facts block opens every brief.
- `vision_sidecar` is live-mounted. Check that no ingestion task is active before any merge that touches it.
- Every lab fix goes into `docs/develop/production_bug_register.md`, with "Production fix (to carry over)", in the
  same commit series.
- Production: read-only only (SELECT, read-only docker exec, under `timeout`).
