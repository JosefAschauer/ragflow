# RC-250 enumeration: which fork-chat refusals read a value the sidecar re-reads

Status: r1, for the design (enumeration only; no design, no code). Base: `00596e935` (branch
`lab/rc250-dialog-snapshot`). r1 applies sol r1 (APPROVE WITH CHANGES, F1-F8; record at the end).

## Question

Go checks the fork-chat refusals (`forkRoute`, `forkRefusals`) on its own reads. The sidecar then serves the turn on
values it reads again. For each refusal trigger: where does the sidecar read the value, is that Go's snapshot or a
fresh read, and what bounds a change between the two reads?

## Hard facts (verified in this session)

- Go reads the refusal snapshot of the dialog once: `ChatSessionDAO.GetDialogByID`
  (`internal/dao/chat_session.go:206-208`, `id = ? AND status = valid`) in `ChatCompletions`
  (`internal/service/chat_session.go:1246`). The permission check before it loads the chat row separately. The fork
  branch gets the `:1246` row unchanged: `forkRoute(ctx, dialog, …)` (`:1267`) and `forkTurn(…dialog: dialog…)`
  (`:1271`) run before the LLM override at `:1321-1346`, the only Go code on this path that changes `dialog`.
- Callers (codegraph): `forkRefusals` ← `forkTurn` (`chat_fork.go:160`) ← `ChatCompletions` (`:1272`); `forkRoute` ←
  `ChatCompletions` (`:1267`) and one test. Sidecar: `run_turn` ← `AnswerWorker.handle` (`canonical_answer.py:367`)
  and `run_turn_sync` (`:701`).
- The frame (`forkanswer.AnswerFrame`, `internal/forkanswer/contract.go`; sidecar `ANSWER_FIELDS`,
  `vision_sidecar/canonical_answer.py:54`) carries `request` (the client body as received, `in.body`), `kbs` (Go's
  dataset rows, `route.FrameKBs`) and `tenant_defaults`. It carries no dialog column.
- The sidecar re-reads the dialog: `DialogService.get_by_id(chat_id)` (`canonical_answer.py:594`), id only, no status
  filter (`common_service.py:306-318`), inside the turn's `try`. This is the only dialog read on the fork path; the
  other vendored `DialogService` reads belong to entry points `run_turn` does not reach. A soft-deleted dialog
  (status invalid) between the reads is still served. A hard-deleted one answers `SetupAnswer("Chat not found!")`
  (`:596-597`), an `error` terminal.
- After the read the sidecar changes `dia.llm_id` (an empty one becomes the tenant's default from a fresh
  `TenantService.get_by_id(dia.tenant_id)`, not from the frame's `tenant_defaults`, `:613-618`) and `dia.llm_setting`
  (`merge_generation_config`, `:619`).
- Entry per mode: a stream turn calls `async_chat` (`canonical_answer.py:645`, `:679`). A non-stream turn calls
  `rag_agent` (`:688`). `rag_agent` falls back to `async_chat` when its own reasoning predicate is off
  (`dialog_service.py:5427-5430`) or for image attachments (`:5438-5441`). Otherwise it runs the agentic loop with
  its own reads (`get_models` `:5444`, web search `:5474`, `:5513`, `meta_data_filter` `:5497-5506`, `:5514`,
  `kb_ids` `:5504`, `:5512`).
- Dataset rows in the sidecar come only from the frame: `install_kb_adapters`
  (`vision_sidecar/canonical_query.py:529-551`) replaces `KnowledgebaseService.get_by_ids` / `get_by_id` with
  readers over the frame's `kbs`. An id outside them raises `SideEffectDenied("kb_scope")`. Vendored
  `get_field_map` (`knowledgebase_service.py:449-459`), `get_models` (`dialog_service.py:620`), `label_question`
  (`tag.py:139`) and `maybe_push_harvest` (`visual_graph_harvest.py:75`) go through the adapter.
- Model construction: `install_endpoint_check` (`canonical_answer.py:207-219`, `:234-244`) checks only the resolved
  host:port against the network allowlist. It does not check the delegation's `tenant_ids`; model resolution runs
  on the fresh `dia.tenant_id`.
- Failure shape when the sidecar refuses after the check: Go has already registered the delegation, created the
  session if needed and stored the question (`chat_fork.go:182-227`). A `boundary` terminal becomes `FailBoundary`
  ("the answer worker refused the turn at its boundary", `chat_fork_stream.go:216-219`); the refusal's own code is
  only logged. A `BaseException` such as `SideEffectDenied` also retires the worker (`canonical_answer.py:395-397`).
- `BoundaryError` raised after `get_by_id` is inside the setup `try` and becomes `TurnError("setup")` (`:624-625`);
  inside the generate handlers it becomes `TurnError("generate")` (`:682-692`). Only the checks before the first
  await raise it bare (comment `:381-383`).

## Table: one row per trigger

Source: B = client body (frame `request`, the same bytes Go checked); D = dialog column; R = dataset row (frame `kbs`);
E = entry point or configuration. "Snapshot": fresh = the sidecar's `get_by_id` row; frame = Go's snapshot.

| # | Refusal (Go, `chat_fork.go`) | Source | Sidecar / vendored read | Snapshot | Bound on a change between the reads |
|---|---|---|---|---|---|
| 1 | invalid_messages, stream_flag, question_and_messages, no_store_history, pass_all_history, chat_model_override (`:328-348`), attachments (`:388-389`) | B | `req` = `turn["request"]` (`canonical_answer.py:571-588`; re-raised as `BoundaryError` for pass_all, no_store, llm_id) | frame | none needed |
| 2 | tts (`:351`) | D `prompt_config.tts` | `get_models` `dialog_service.py:685` builds `tts_mdl`; `:534` (solo path); `rag_agent` `get_models` `:5444` | **fresh** | the network allowlist only (Facts, model construction) |
| 3 | use_kg (`:354`) | D `prompt_config.use_kg` | `dialog_service.py:1746` | **fresh** | the worker sets `settings.kg_retriever = None` (`canonical_query.py:613`, `configure`, from `canonical_answer.py:339`): a reached branch fails as a generation error |
| 4 | sql_retrieval (`:357`) | R `parser_config.field_map` | `get_field_map` → adapter (`:1376`) | frame | — |
| 5 | web_search (`:362-366`) | D `prompt_config` (provider and key) + B `internet` | `_should_use_web_search(dialog.prompt_config, kwargs["internet"])` `:1261`; `rag_agent` `:5474`, `:5513` | **fresh** (D part); frame (B part) | provider sockets go through the audit allowlist (`canonical_bootstrap.py:167-193`): a host not allowed raises `SideEffectDenied`, the worker retires |
| 6 | reasoning (`:369-375`): body key present → its truth value; else dialog truthy and not `0`/`"0"` | B + D, **predicate differs** | `rag_agent` `:5427-5430` (same predicate as Go); `async_chat` `:1565`, `:1897`: `prompt_config.get("reasoning") or kwargs.get("reasoning")` | **fresh** (D part); frame (B part) | none. **Gap without a race** (see F-0) |
| 7 | keyword (`:376`) | D `prompt_config.keyword` | `:1523` | **fresh** | none |
| 8 | cross_languages (`:379`) | D `prompt_config.cross_languages` | `:1516-1518` | **fresh** | none |
| 9 | toc_enhance (`:382`) | D `prompt_config.toc_enhance` | `:1733` | **fresh** | none |
| 10 | tag_kb_ids (`:385`) | R `parser_config.tag_kb_ids` | adapter (`tag.py:139`) | frame | — |
| 11 | vision_rerank (`:391-394`) | D `llm_setting.vision_rerank_id` / `tenant_vision_rerank_id` (the body's generation keys cannot set them) | `get_models` `:674-683` | **fresh** | the network allowlist only |
| 12 | meta_filter_auto (`:397-401`) | D `meta_data_filter.method` | `async_chat` `:1350-1359`; `rag_agent` `:5497-5506`, `:5514` | **fresh** | none |
| 13 | visual_graph_harvest (`:403`) | R `parser_config.visual_graph_harvest` | adapter (`visual_graph_harvest.py:75`) | frame | — |
| 14 | `forkRoute`: profile, dataset_id_spelling, fork-vs-upstream (`chat_fork.go:75-121`) | D `kb_ids` (Go: `dialogKBIDs` `:53-63` drops duplicates and non-string or empty ids) + R | `dialog.kb_ids` raw at `get_models` `:620`, `get_field_map` `:1376`, `_detect_symbol_domains` `:1521`, metadata `:1358-1359`, retrieval `:1573`, `:1629`, `async_chat` `:1263`; `rag_agent` `:5504`, `:5512` | **fresh** ids, frame rows | an added id: `SideEffectDenied("kb_scope")`, worker retires. A removed id: the turn runs on a subset (follow-up reuse `:1548-1556` can still reuse prior evidence from the history). All ids removed, `async_chat` route: the solo-chat branch, which Go would have routed upstream |
| 15 | `forkRoute` `ErrForkChat`: body not served (`:113-114`), no answer workers (`:120-121`) | E | — | — | not a dialog value |
| 16 | `route.ParserConfigs` (`:156-158`): `parser_config`, `fork_profile` (before `forkRefusals`) | R | adapter | frame | — |

## Other dialog columns the turn reads fresh (no refusal reads them)

`llm_id`, `tenant_llm_id`, `tenant_id`, `llm_setting` keys other than row 11 (generation config, `rerank_*`,
`vision_*`), `prompt_config` keys other than rows 2-9 (`system`, `parameters`, `quote`, `empty_response`,
`vision_answer_expansion`, …), `top_n`, `top_k`, `similarity_threshold`, `vector_similarity_weight`, `rerank_id`,
`tenant_rerank_id`, `do_refer`, `language`, `status`. Go checks none of them in `forkRefusals` or `forkRoute`.
`tenant_id` is not bound by the delegation in model construction (Facts): model resolution and the empty-`llm_id`
default use the fresh row's tenant. Whether any writer changes a dialog's `tenant_id` is for the design to check.

## Findings for the design

- F-0 (no race; separate register entry): row 6's predicates differ. Go serves a turn whose body says
  `reasoning: false` (or whose dialog says `"0"`), but vendored `async_chat` runs `DeepResearcher` when
  `prompt_config.reasoning` is Python-truthy, whatever the body says. Stream turns reach it directly; non-stream turns
  reach it through `rag_agent`'s fallback (`:5429`), which passes the body's value on. This is on one snapshot, so it
  is not RC-250's race; it is filed as its own entry.
- F-1: The fresh reads that can reopen a refused feature are four dialog columns: `prompt_config` (rows 2, 3, 5-9),
  `llm_setting` (row 11), `meta_data_filter` (row 12) and `kb_ids` (row 14). The body and the dataset rows are
  already one snapshot. `tenant_id` and `status` are read fresh too and are not refusal triggers (see above).
- F-2: Rows 5 and 6 combine the body (frame) and the dialog. Only the dialog part is exposed to the race.
- F-3: A sidecar-side refusal adds a failure after the question is stored, and the client gets `FailBoundary` (or a
  `TurnError` phase), not the refusal's code (Facts). A design where the turn runs on the values Go checked adds no
  failure state.
- F-4: The fresh `llm_setting` is changed by `merge_generation_config` after the read. Any value taken from Go must
  replace the row's column before that merge, so the body's generation config still applies on top.
- F-5: Wire fidelity. Go's view of the columns already differs from the fork's:
  - `entity.JSONMap.Scan` (`internal/entity/base.go:150-185`) decodes into `map[string]interface{}` (numbers as
    `float64`: `1.0` re-encodes as `1`; integers above 2^53 lose value at the scan). It also unwraps a JSON-encoded
    string one level; the fork's `JSONField.python_value` (vendor `db_models.py:162-178`) does not and would see a
    `str`.
  - A NULL `meta_data_filter` is nil in Go and `{}` in the fork (`db_models.py:1495`, `:1509`).
  - `kb_ids` is `entity.JSONSlice`; Go routes on `dialogKBIDs` (normalised), the fork reads the raw list.
  Any frame value must carry the column as the fork reads it (or the design must state the normalisation), pinned
  with one golden tested on both sides (precedent: `testdata/answer_tenant_defaults.json`,
  `TestTenantDefaultsGolden`, `TenantDefaultsTests`).
- F-6: Row 14's "all ids removed" case changes the turn's mode on the `async_chat` route (solo chat on a fork-routed
  turn). A design that takes `kb_ids` from Go closes it. The added-id case already fails closed.

## Review record

- sol r1 (gpt-6.2-sol, 2026-11-23): Codex BLOCK; reviewer verdict APPROVE WITH CHANGES. F1 (row 6 predicate, High),
  F2 (`rag_agent` reads), F3 (`tenant_id` / endpoint bound), F4 (rows 3 and 5 bounds), F5 (rows 15-16, `dialogKBIDs`),
  F6 (anchors), F7 (status predicate, other failure shapes), F8 (F-5 fidelity) — all applied above after a check
  against the source; F1 verified at `dialog_service.py:1565`, `:1897` and `chat_fork.go:369-375`.
