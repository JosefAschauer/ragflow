# S3d evidence: S3c deploy, F5, S33 re-run (2026-10-24)

Handover: `handover_s3d_deploy.md`. Procedure: `w2d/s33_evidence.md` §Deploy.

## Deploy

- Source: main checkout at `76bad9967` (S3c merge `295390834` plus the S3c checkpoint docs commit; no code change
  between them), clean apart from the untracked `.codegraph/`, `.serena/` and two old audit windows.
- Preflight: `ingestion_task` COMPLETED 112 / FAILED 8 / STOPPED 2 (none RUNNING); host 20 GiB available.
- Backups (`/home/jo/rf/ragflow-go-lab/backups/`): `ragflow_server.20261024_pre_s3c` (sha256 `601eee5f…`, the W2d
  binary), `service_conf.go-lab.yaml.20261024_pre_s3c`, `ragflow_go_20261024_pre_s3c.sql.gz` (dump completed
  19:58:30).
- Build: `build.sh --go` in `ragflow-go-lab-builder:local` on the `build-rc2` root (repository read-only, `bin` in the
  session scratchpad); `readelf -p .comment`: `Linker: Ubuntu LLD 20.1.8`. In the app image `--help` and
  `--api --help` print their usage and exit 1 (the documented help exit). Binary installed by rename as
  `build/bin/ragflow_server`, sha256 `be8a734028debf03…`. `service_conf` unchanged (`log.level: info` from W2d).
- api recreated 19:59:25, then admin (shared netns); ingestor not touched (still the old binary inode, `warn`).
- Workers ready: `canonical-validate` 19:59:38, `canonical-admit` / `canonical-query` 19:59:59 (import 26.0 s),
  `canonical-answer` 20:00:01 (import 27.7 s, RSS 1,601 MiB, `masked` logged).
- Retrieval smoke 4/4, `POST /api/v1/retrieval`, HTTP 200 code 0, 30 chunks each: TCM 16.6 s, Psychology 6.0 s,
  music 3.7 s (top 0.0107/0.0105/0.0103); TCM with `rerank_id jinaai/jina-reranker-m0@default@VLLM` 24.1 s, top
  0.8947/0.8406/0.8359, unchanged from W2d and R1.
- Logs since 19:59: 0 `byte drift|traceback|panic` in api, admin and ingestor.
- Egress: `w1/l14_probes.sh` PASS, 3 expected reachable (`model-egress:18080`, `jina-reranker-m0:8000`,
  `openrouter.ai:443`), 344 blocked (W2d: 337; the run-time discovery found more production/gateway targets),
  0 unexpected; sshd at the gateways reachable as declared.

## F5: recorded as a lab defect; the throwaway dialog is not reconfigured

Read-only comparison (bounded `timeout`, SELECT only) of the throwaway `4fd968f6…` with production's active music
dialog `9f3f7f847c6711f1b87fb7e4956d8186` (`rag_flow.dialog`, same tenant `18ae692a…`, kb `fb3d6b9e…`; two other
production music dialogs are prompt copies with the same model fields):

| Field | Lab throwaway | Production music |
|---|---|---|
| `llm_id` | `lab-chat-stub@chat-stub@OpenAI-API-Compatible` | `deepseek-V4-Pro@LLM@OpenAI-API-Compatible` |
| `rerank_id` | empty | `jinaai/jina-reranker-m0@default@VLLM` |
| `top_n` / `similarity_threshold` | 6 / 0.1 | 8 / 0.2 |
| `llm_setting` | `{}` | 23 keys: `vision_multimodal_answer` true, `vision_grounding_enabled` true, `vision_grounding_id` `gemini-2.5-pro@LLM@OpenAI-API-Compatible`, `tenant_vision_grounding_id` (a production `tenant_llm` row id), `vision_topk` 20, `vision_sparse_topk` 24, `rerank_blend_alpha` 0.7, `model_type` `["chat","vision"]`, … |
| `prompt_config.empty_response` | the default "Sorry! No relevant content …" | `""` |
| `prompt_config` other | default system prompt, `parameters` [knowledge] | strict "solely from this dataset" system prompt, `parameters` [knowledge, date], `cross_languages` [Russian, German, English], `keyword` false, `reasoning` false |

Why F5 stays a lab defect instead of a configuration change:

- **Paid models.** Production's music path runs its chat on `deepseek-V4-Pro` and its Stage-1 grounder on
  `gemini-2.5-pro`. Configuring the lab dialog the same makes every music turn a paid live turn, which the handover
  reserves for the operator's OK (as for TCM).
- **Production's path cannot be reproduced on the stub.** `_resolve_grounder_model`
  (`vision_sidecar/vendor/api/db/services/vision_pipeline.py:5572`) takes the dialog's grounding id, else a VLM-capable
  chat model, else the tenant's `img2txt_id`; with none it returns `None` and the turn falls back to the text-only
  answer path. The lab tenant's `img2txt_id` is empty and the stub model is chat-only, so `vision_multimodal_answer`
  with the stub still ends on the text-only path, where the five selected vision `region` chunks have empty
  `content` and `kb_prompt` keeps 0 evidences (S3b F5).
- **The live stub would refuse an answer call.** `chat-stub:18090` is `harness/chat_stub.py` in strict mode: a body
  without a fixture, or outside a run, is a MISS answered HTTP 500. S3b's music recording ran on
  `harness/answer_stub.py` (loopback 18091 in `compose.w2a-step0.yml`), not on this stub.

Consequence for S33: its pass criteria are the gateway's (no refusal, no ledger entry, the S29 page window counted as
`text_scroll`). The expected answer of a music turn on this dialog is the dialog's `empty_response`; a stub HTTP 500
would mean the turn reached a chat call and is recorded as such. A music turn on production's configuration is a
paid turn and needs the operator's OK; it would also exercise the multimodal path's object reads, which S33 does not.

## S33 re-run (stub dialog `4fd968f6…`, music; not paid)

Chat stub state before the first turn: `{"active": null, "unscoped": 12, "requests": 0}`.

| Turn | Request | Result | Turn log |
|---|---|---|---|
| non-stream, 20:09:12 | `{"chat_id": "4fd968f6…", "question": "How is a major scale built?", "stream": false}` | HTTP 200 after 32.5 s, code 0, answer = the dialog's `empty_response`, `"final": false`, `reference {"chunks": []}` | `outcome final`, `retire false`, `events 0`, `refusals []`, admitted `{doc_meta_exists 1, doc_meta_retrieve 2, doc_meta_scroll 1, text_exists 11, text_index 1, text_info 1, text_query 1, text_scroll 10, vision_exists 4, vision_info 1, vision_query 2}` |
| stream, 20:09:59 | the same with `"stream": true` | HTTP 200 after 31.9 s: 2 keepalive comments, a non-final frame (`empty_response`, no references), the final frame (`empty_response`, `reference.total 89`, `total_scope candidate_window`, chunks and doc aggregates), then `data: true` | `outcome final`, `retire false`, `events 2`, `refusals []`, admitted counts identical to the non-stream turn |

- **Gateway criteria: PASS.** Both turns ran past the section step that refused every W2d turn (`filter` on the third
  text scroll, `w2d/s33_evidence.md`): no refusal, no ledger entry, `text_scroll` 10 admitted (W2d: 2 admitted, then
  refused). The turn log counts by request class, not by shape, so the S29 page window is not named separately; it
  is inside `text_scroll` and was not observed on the wire this time.
- **Answer: F5 as expected.** Both turns answered `empty_response`.
- **Chat stub.** Each turn sent one chat request to `chat-stub:18090`: the same request hash four times
  (~0, 2, 5, 12 s after the first; the client's retries), each an unscoped MISS answered HTTP 500 (`unscoped`
  12 → 16 → 20). The fork handled the failure and continued to the empty-response branch; about 12 s of each turn
  is these retries. Which call site sends it is not identified (the stub records no body outside a run; candidates
  are the pre-retrieval calls of `w2a/chat_calls.md`, P1-P3 and S1).
- **Non-stream shape (RC-30).** The non-stream reply is the fork's non-final placeholder without references, because
  the fork's empty-response branch yields the placeholder first and the non-stream route keeps the first yield. Same
  code in production (`dialog_service.py:2161`, `chat_api.py` non-stream branch); registered as RC-30, not fixed here.
- Logs after both turns: api and admin have no `fork worker ended` and no Warn line; 0 `byte drift|traceback|panic` in
  api, admin and ingestor since the deploy. The ingestor's only Warn lines are the known `Admin server is
  unavailable` (it dials `0.0.0.0:9381` in its own namespace; older than W2d).
- No TCM turn (needs the operator's OK).
