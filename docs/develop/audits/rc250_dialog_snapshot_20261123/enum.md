# RC-250 enumeration: which fork-chat refusals read a value the sidecar re-reads

Status: r0, for review (enumeration only; no design, no code). Base: `00596e935` (branch `lab/rc250-dialog-snapshot`).

## Question

Go checks the fork-chat refusals (`forkRoute`, `forkRefusals`) on its own reads. The sidecar then serves the turn on
values it reads again. For each refusal trigger: where does the sidecar read the value, is that Go's snapshot or a
fresh read, and what bounds a change between the two reads?

## Hard facts (verified in this session)

- Go reads the dialog once: `ChatSessionDAO.GetDialogByID` (`internal/dao/chat_session.go:206`, `status = valid`)
  in `ChatCompletions` (`internal/service/chat_session.go:1246`). The fork branch gets this row unchanged:
  `forkRoute(ctx, dialog, …)` (`:1267`) and `forkTurn(…dialog: dialog…)` (`:1271`) run before the LLM override at
  `:1321-1346`, which is the only Go code on this path that changes `dialog`.
- `forkRefusals` (`internal/service/chat_fork.go:327`) has one caller, `forkTurn` (`:160`). Impact:
  `forkTurn` → `ChatCompletions` (codegraph impact).
- The frame (`forkanswer.AnswerFrame`, `internal/forkanswer/contract.go`; sidecar `ANSWER_FIELDS`,
  `vision_sidecar/canonical_answer.py:54`) carries `request` (the client body as received, `in.body`), `kbs` (Go's
  dataset rows, `route.FrameKBs`) and `tenant_defaults`. It carries no dialog column.
- The sidecar re-reads the dialog: `DialogService.get_by_id(chat_id)` (`canonical_answer.py:594`), inside the turn's
  `try`. It then changes `dia.llm_id` (tenant default, `:613-618`) and `dia.llm_setting`
  (`merge_generation_config`, `:619`) and passes `dia` to vendored `async_chat` / `rag_agent`.
- Dataset rows in the sidecar come only from the frame: `install_kb_adapters`
  (`vision_sidecar/canonical_query.py:529-551`) replaces `KnowledgebaseService.get_by_ids` / `get_by_id` with
  readers over the frame's `kbs`. An id outside them raises `SideEffectDenied("kb_scope")`. Vendored
  `get_field_map` (`knowledgebase_service.py:449-459`) and `get_models` (`dialog_service.py:620`) go through
  `get_by_ids`.
- Failure shape when the sidecar refuses after the check: Go has already registered the delegation, created the
  session if needed and stored the question (`chat_fork.go:182-227`). A `boundary` terminal becomes
  `FailBoundary` ("the answer worker refused the turn at its boundary", `chat_fork_stream.go:216-219`). The client
  does not see the refusal's own code. A `BaseException` such as `SideEffectDenied` also retires the worker
  (`canonical_answer.py:394-396`).
- `BoundaryError` raised after `get_by_id` would be inside the `try` and become `TurnError("setup")` (`:624-625`).
  Only the checks before the first await raise it bare (comment `:381-383`).

## Table: one row per trigger

Source: B = client body (frame `request`, the same bytes Go checked); D = dialog column; R = dataset row (frame `kbs`).
"Sidecar read": fresh = `get_by_id` row; frame = Go's snapshot.

| # | Refusal (Go, `chat_fork.go`) | Source | Sidecar / vendored read | Snapshot | Bound on a change between the reads |
|---|---|---|---|---|---|
| 1 | invalid_messages, stream_flag, question_and_messages, no_store_history, pass_all_history, chat_model_override, attachments (`:328-346`, `:387`) | B | `req` = `turn["request"]` (`canonical_answer.py:571-588`; re-raised as `BoundaryError` for pass_all, no_store, llm_id) | frame | none needed |
| 2 | tts (`:351`) | D `prompt_config.tts` | `get_models` `dialog_service.py:685` builds `tts_mdl`; `:534` (solo path) | **fresh** | model construction goes through the worker's endpoint check only |
| 3 | use_kg (`:354`) | D `prompt_config.use_kg` | `dialog_service.py:1746` | **fresh** | none |
| 4 | sql_retrieval (`:357`) | R `parser_config.field_map` | `get_field_map` → adapter (`:1376`) | frame | — |
| 5 | web_search (`:362-366`) | D `prompt_config` (provider and key) + B `internet` | `_should_use_web_search(dialog.prompt_config, kwargs["internet"])` `:1261` | **fresh** (D part); frame (B part) | none |
| 6 | reasoning (`:369-375`) | B `reasoning`, else D `prompt_config.reasoning` | `rag_agent` `:5427`; `async_chat` `:1565` | **fresh** (D part); frame (B part) | none |
| 7 | keyword (`:376`) | D `prompt_config.keyword` | `:1523` | **fresh** | none |
| 8 | cross_languages (`:379`) | D `prompt_config.cross_languages` | `:1516-1518` | **fresh** | none |
| 9 | toc_enhance (`:382`) | D `prompt_config.toc_enhance` | `:1733` | **fresh** | none |
| 10 | tag_kb_ids (`:385`) | R `parser_config.tag_kb_ids` | dataset rows via adapter | frame | — |
| 11 | vision_rerank (`:391-394`) | D `llm_setting.vision_rerank_id` / `tenant_vision_rerank_id` | `get_models` `:674-683` | **fresh** | model construction as row 2 |
| 12 | meta_filter_auto (`:397-401`) | D `meta_data_filter.method` | `:1350-1359` (`apply_meta_data_filter`) | **fresh** | none |
| 13 | visual_graph_harvest (`:403`) | R `parser_config.visual_graph_harvest` | dataset rows via adapter | frame | — |
| 14 | `forkRoute`: profile, dataset_id_spelling, fork-vs-upstream (`chat_fork.go:75-121`) | D `kb_ids` + R | `dialog.kb_ids` read fresh at `get_models` `:620`, `get_field_map` `:1376`, `_detect_symbol_domains` `:1521`, metadata `:1358-1359`, retrieval `:1573`, `:1629`, and `async_chat` `:1263` (no kb_ids and no web search: solo chat) | **fresh** ids, frame rows | an added id: `SideEffectDenied("kb_scope")`, worker retires. A removed id: the turn runs on a subset. All ids removed: the solo-chat branch, which Go would have routed upstream |

## Other dialog columns the turn reads fresh (no refusal reads them)

`llm_id`, `tenant_llm_id`, `tenant_id`, `llm_setting` keys other than row 11 (generation config, `rerank_*`,
`vision_*`), `prompt_config` keys other than rows 2-9 (`system`, `parameters`, `quote`, `empty_response`,
`vision_answer_expansion`, …), `top_n`, `top_k`, `similarity_threshold`, `vector_similarity_weight`, `rerank_id`,
`tenant_rerank_id`, `do_refer`, `language`. Go checks none of them in `forkRefusals` or `forkRoute`. `tenant_id`
scopes model construction against the delegation's `tenant_ids`; a change of it does not open a refused feature.

## Findings for the design

- F-1: The fresh reads that can reopen a refused feature are four dialog columns: `prompt_config` (rows 2, 3, 5-9),
  `llm_setting` (row 11), `meta_data_filter` (row 12) and `kb_ids` (row 14). The body and the dataset rows are
  already one snapshot.
- F-2: Rows 5 and 6 combine the body (frame) and the dialog. Only the dialog part is exposed.
- F-3: A sidecar-side refusal adds a failure after the question is stored, and the client gets `FailBoundary`, not
  the refusal's code (Facts). A design where the turn runs on the values Go checked adds no failure state.
- F-4: The fresh `llm_setting` is changed by `merge_generation_config` after the read. Any value taken from Go must
  replace the row's column before that merge, so the body's generation config still applies on top.
- F-5: Wire fidelity. `entity.JSONMap` decodes the column into `map[string]interface{}` (numbers as `float64`).
  Re-encoding it can change number text (e.g. `1.0` → `1`, large integers). Any frame value must keep the column's
  JSON value as the fork reads it. This needs a design choice and one golden tested on both sides (precedent:
  `testdata/answer_tenant_defaults.json`, `TestTenantDefaultsGolden`, `TenantDefaultsTests`).
- F-6: Row 14's "all ids removed" case changes the turn's mode (solo chat on a fork-routed turn). A design that
  takes `kb_ids` from Go closes it. The added-id case already fails closed.
