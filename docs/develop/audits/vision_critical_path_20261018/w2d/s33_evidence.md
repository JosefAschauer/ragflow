# W2d deploy and the S33 cell (2026-10-24)

Main `1c7df1749` (W2d merge `ce330587b`). Result: **deploy verified; S33 FAIL**. The S27 pair is observed
through the Go gateway, but the turn then ends `gateway_refusal` on an answer-only chunk read that the gateway
grammar has no shape for.

## Deploy

- Preflight: `ingestion_task` COMPLETED 112 / FAILED 8 / STOPPED 2 (none RUNNING); MySQL `golab_answer` has
  `SELECT ON ragflow_go.*` only; `/home/jo/rf/config_go/secrets/answer-db-password` present (0640).
- Backups (`/home/jo/rf/ragflow-go-lab/backups/`): `ragflow_server.20261024_pre_w2d`,
  `service_conf.go-lab.yaml.20261024_pre_w2d`, `ragflow_go_20261024_pre_w2d.sql.gz` (dump completed 14:02:19).
- Build: `build.sh --go` in the offline builder on the `build-rc2` root; linker Ubuntu LLD 20.1.8; `--help` and
  `--api --help` exit 0 in the app image. Binary swapped by rename (sha256 `601eee5f…`).
- Lab conf: `fork_sidecar.answer` `{workers: 1, endpoints: [model-egress:18080, jina-reranker-m0:8000,
  openrouter.ai:443, chat-stub:18090], db_user: golab_answer}`, the other keys at the §6.3 defaults. `log.level:
  info` added: upstream's default is `warn`, which dropped every pool's `fork worker ready` and W2d's per-turn
  `fork answer turn` line (the C5 evidence channel). The ingestor has not been recreated and still runs at `warn`.
- api and admin recreated (14:02:52; again 14:27:33 for the log level); the ingestor was not touched.
- `fork worker ready` for `canonical-answer`: import 25.4 s, RSS 1,527 MiB, `masked` logged (same set as W2a).
- Retrieval smoke 4/4: TCM, Psychology and music HTTP 200 with 30 chunks each (top 0.0107/0.0105/0.0103); TCM
  reranked 0.8947/0.8406/0.8359, unchanged from R1.
- Logs since the deploy: 0 `byte drift|traceback|panic` in api, admin and ingestor. The ingestor's `Admin server is
  unavailable` warnings (it dials `0.0.0.0:9381` in its own namespace) are older than this deploy: 1,456 since
  13:00.
- Egress: `w1/l14_probes.sh` PASS, 3 expected reachable, 337 blocked, 0 unexpected; the new reach
  `chat-stub:18090` is REACHABLE from the api.

## Lab data change made for S33

Tenant `18ae692a…` has `llm_id` `lab-chat-stub@chat-stub@OpenAI-API-Compatible`, but the stub's instance and
model existed only under tenant `b6d5c4fe…` (ingest-check), so chat creation answered `llm_id … doesn't exist`
(design §3.3 assumed it resolves). Both rows were copied under the tenant's `OpenAI-API-Compatible` provider
`290ba289…`: instance `3cd033fed1f347579683db3fc1e0371e` (`chat-stub`, base_url `http://chat-stub:18090/v1`) and
model `1cf6ecad1ad44b63bcb27cc5ff033f37` (`lab-chat-stub`, chat). The instance's `api_key` is the dummy
`lab-chat-stub`, because the fork's OpenAI client refuses an empty key (the first turn: code 100 `Missing
credentials`; W2a's step-0 harness used a dummy key the same way). The rows are kept; deleting both reverts
the change. Throwaway chat `4fd968f6552d4a44b20d842b8af51aa1` (`w2d-s33-music-throwaway`, music, stub) is kept for
the re-run.

## S33 turn

`POST /api/v1/chat/completions {"chat_id": "4fd968f6…", "question": "How is a major scale built?", "stream":
false}` → HTTP 200, `{"code":102,"message":"lab failure gateway_refusal: …"}` after 26 s, reproduced three times.
Turn log:

```
fork answer turn  outcome gateway_refusal  retire false  events 0  refusals ["filter"]
admitted {doc_meta_exists 1, doc_meta_retrieve 1, doc_meta_scroll 1, text_exists 4, text_index 1, text_info 1,
          text_query 1, text_scroll 2, vision_exists 4, vision_info 1, vision_query 2}
fork worker ended  stderr "canonical-answer: retired refused"   (respawn ready after ~24 s)
```

- **S27 observed:** `doc_meta_exists` 1 and `doc_meta_scroll` 1 (`_detect_symbol_domains` step 2 on a dataset
  without `symbol_domain`), plus `doc_meta_retrieve` 1 (S26).
- **The refused request** was captured on the api's loopback: a throwaway container in the api's network namespace
  with only `NET_RAW` ran an `AF_PACKET` reader on the gateway port, observing traffic and changing nothing. It is
  the third text scroll; all three bodies are in `s33_text_scrolls.json`, without headers or tokens:

  ```
  POST /qdrant/collections/ragflow_<tenant>/points/scroll  {limit 256, with_payload true, with_vector false}
  must: doc_id match.value <one doc>; page_num_int match.any [23,24,25,26,71,72];
        is_empty artifact_group_kind, compile_kwd, navigation_kind_kwd; kb_id match.any [music]
  must_not: available_int < 1
  ```

  The reader is `section_evidence.PageChunks.prefetch` (`vision_sidecar/vendor/api/db/services/section_evidence.py:76`),
  which builds the section step's page window. No `leafSpec` in `internal/forkquery/shapes.go:216-240` admits it:
  `doc_id` is a single `match.value`, and `page_num_int` is not an admitted key. `GatewayRefused` is a
  `BaseException`, so the reader's callers cannot swallow it and the turn fails.
- **A second answer-only reader with its own shape** is in the same family:
  `vision_pipeline.py:4281`, the continuation pull-in (`doc_id` + `page_num_int` page+1, with only the navigation
  exclusion). It is not reached yet because the first refusal ends the turn. Other answer-only readers may sit
  behind these two.

## Findings

1. **Answer-mode chunk-read shapes were never enumerated** (High, blocks every fork chat turn that reaches the
   section step). W2c enumerated doc-meta readers only and recorded the chunk-content shapes as the existing
   S16-S25 (`w2c_audit.md` §4). W2a's turns ran against a recorder that stored hashes, not bodies, so no evidence
   existed. Next: an enumeration audit of every Qdrant reader on the answer path against the gateway grammar,
   recorded bodies included, then a reviewed design, before any gateway change.
2. **The turn log's `retire` is false on gateway refusal** (Low). `chat_fork_stream.go:100` returns before
   `retire = terminal.Retire` (:117), but the worker did retire. The pool's kill and respawn do not depend on the field.
3. **Info-level turn evidence is off by default** (Low, operational). Under upstream's `warn` default, a
   failed or refused turn leaves only `fork worker ended` in the log. The lab now runs at `info`; logging a
   failed turn at Warn would make it visible at the default level.
