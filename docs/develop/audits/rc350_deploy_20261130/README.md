# Deploy 2026-11-30: Go binary `c9522190` (RC-350)

- Source: `spike/go-qdrant-rc1` at `9fb8c04a5` (merge of `lab/rc350-visible-answer`: `153d9f0c9` fix, `b41c631cc`
  and `ee19799c6` pins, `3db60aa67` wording). The binary was built at `153d9f0c9`. The diff `153d9f0c9..9fb8c04a5`
  changes only tests, one doc and comments in `openai_chat.go` and `think_tag.go`, so the binary matches the merged
  tree.
- Build: offline `build.sh --go` in `ragflow-go-lab-builder:local`, mounts at `build-u2adm`, output
  `build-u2adm/bin-rc350/ragflow_server`. Linker: Ubuntu LLD 20.1.8. sha256 prefix `c95221909b7911f6`.
- Help: `--api`, `--ingestor` and `--admin` each print their usage and exit 1, the intended help exit (through
  `--entrypoint` in `ragflow-go-lab-app:local`).
- Gates on the merged tree: `./internal/service/...` green (rc 0, before the deploy).
- Preflight: 0 active `ingestion_task` rows. `task` rows with a task type and progress < 1: only 3 idle
  `visual_graph_due` markers at progress 0.
- Swap at 10:35Z:
  - stopped api, ingestor and admin;
  - backed up the old binary `32d0999d` to `ragflow-go-lab/backups/ragflow_server.pre-rc350-20261130T103544Z`;
  - wrote `.new` and ran `mv -f`;
  - ran `compose.go-app.yml up -d --no-deps --pull never --force-recreate` (containers started 10:35:55Z,
    `smoke/swap_time.txt`).

  Result: all 3 containers run `c9522190` (sha256 checked inside each), RestartCount 0. The API answered a ping
  within 5 s.
- Smoke (`smoke.py`, result `smoke/result.txt`): 26/26 PASS, first run. For every model call, the chat stub
  (script mode) replied `<think>Stub reasoning line.</think>| a | b |\n|---|---|\n| 1 | 2 |`. The stub cuts a
  stream into pieces at whitespace, so the think tags cross piece boundaries.
  - R: retrieval on Psychology, music and TCM returned 30 chunks each.
  - N: native stream turn on a throwaway chat without datasets (solo path, `AsyncChatSolo`). The final event's
    answer is exactly `<think>Stub reasoning line.</think>\n\n| a | b |…`, the fork form.
  - L: legacy stream turn. The closing frame has `final:true` and the same fork-form answer.
  - O1: OpenAI stream (`/api/v1/openai/<chat_id>/chat/completions`, `extra_body.reference` true). The last chunk's
    `delta.final_content` is exactly the fork form.
  - O2: OpenAI non-stream. `message.content` is the table body only, with no `<think>`.
  - A: Ask through a throwaway search app (`search_config` `kb_ids` = [TCM], `chat_id` = the stub;
    `POST /searches/<id>/completions`). The final event's answer is exactly the fork form, with no error frame. No
    shared configuration was changed.
  - The throwaway chat and search app were deleted. A list scan afterwards found no `smoke1130-` leftovers.
- RC-352 (observation only, no fix): the symptom shows. The OpenAI stream sent the inline reasoning as
  `delta.content`: the joined content deltas are `<think>Stub reasoning line.</think>| a | b |…`, and
  `reasoning_content` was empty in every chunk (`smoke/openai_stream_frames.json`).
- Logs since 10:35:55Z (`logs_*.txt`, api 99 lines, ingestor 53, admin 39): no `byte drift`, `traceback`, `panic`
  or error lines.
- Not exercised:
  - a turn on a chat with datasets (the `AsyncChat` stream final with citations, U2) and on a fork chat;
  - the agentic final (U6);
  - native non-stream;
  - the latent tool paths (U2 tool, U7);
  - a reply whose reasoning quotes `**ERROR**`.

  These are covered by unit pins only.
- Rollback: copy `backups/ragflow_server.pre-rc350-20261130T103544Z` over `build/bin/ragflow_server` (`.new` +
  `mv -f`), then recreate the 3 services.
