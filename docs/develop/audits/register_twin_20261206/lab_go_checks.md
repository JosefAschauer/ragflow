# Lab Go checks for the register (read-only, 2026-12-06)

Hard facts: main checkout `/home/jo/rf/ragflow_go` (spike/go-qdrant-rc1); U0 worktree `/home/jo/rf/ragflow_go-u0` (HEAD 6e707ad8d); fork `de13f98db`. No tests, builds, docker or network.

## 1. RC-119 unlocked read in `DatasetParserConfigBlock`

ANSWER: NO. The only production caller reads the stored config inside the transaction that holds the row locks.

- `internal/forksettings/dataset.go:257` -- `DatasetParserConfigBlock(work, stored)`. codegraph callers: `planForkDatasetConfig` (`internal/service/dataset/fork_routes.go:767`) and two tests (`forksettings/golden_test.go:511`, `dataset_test.go:39`).
- `fork_routes.go:544` -- the sole caller of `planForkDatasetConfig`, inside the `apply` callback of `ForkProfileDAO.UpdateConfig`.
- `fork_routes.go:523-524` -- `dao.DB...Transaction(...)`; the first statement is `lockAccessibleDatasetForUpdate` (kb row `SELECT ... FOR UPDATE`, `internal/service/dataset/update.go:634-640`), so the knowledgebase row is locked before the config read.
- `fork_routes.go:543` + `internal/dao/fork_profile.go:245-259` -- `UpdateConfig` opens a transaction, calls `readProfileConfig(ctx, tx, kbID, true)` (`fork_profile.go:164-171`, `clause.Locking{Strength: "UPDATE"}` on the `fork_dataset_profile` row), then `apply(tx, stored)`. `stored` is the locked read; the write is `fork_profile.go:270`, same tx.
- `fork_routes.go:719-722` + `internal/service/dataset/fork_vision_settings.go:268-296` -- the vision first pass (`held == nil`) rolls back after answering refusals; the second pass is a new tx that takes the kb row and profile row locks again and re-plans on the locked config. No decision is carried from the first pass without a re-read.
- `updateForkDatasetPass` is also reached only through `UpdateForkDataset` (`fork_routes.go:479`) and `updateForkDatasetVision` (`fork_vision_settings.go:283,296`).

FACTS: the lab Go port has no unlocked read decision for the echo/parent_child flattening; the `stored` it inspects is read FOR UPDATE under the kb row lock, in the same tx as the write (`fork_profile.go:270`). The prod Python read of unlocked `kb.parser_config` has no Go twin on this path.
OPEN: the Go `UpdateDataset` path for non-fork-profile datasets (`internal/service/dataset/update.go:187`, also uses `lockAccessibleDatasetForUpdate`) was not traced; it does not call `DatasetParserConfigBlock` (callers list above).

## 2. Google reasoning duplicate (U0-G review F4)

File: `internal/entity/models/google.go` (the brief's "google.go:576-580"). `cmp` of main and U0 copies: identical, so the lines are the same on both.

- `google.go:572` -- `content := response.Text()`. genai v1.54.0 `Text()` (`/home/jo/go/pkg/mod/google.golang.org/genai@v1.54.0/types.go:3392-3397`) concatenates only non-thought text parts.
- `google.go:575-580` -- with `Thinking=true`, `responseContent = response.Candidates[0].Content.Parts[0].Text` with no `Part.Thought` check.
- `google.go:583-588` sends it as reasoning (`sender(nil, &responseContent)`), then `google.go:590-595` sends `content` as answer.
- No Go code sets `ThinkingConfig`/`IncludeThoughts` (grep over `internal/`: only deepseek `applyDeepSeekThinkingConfig` matches; `googleGenerateContentConfig` has no thinking field). INFERRED: with thoughts not requested the API returns no thought parts, so `Parts[0]` is the answer part and the same text is emitted as reasoning and as answer on almost every text chunk (a chunk whose first part is a function call or empty is the exception).

Reach in the lab:
- `internal/entity/models/factory.go:50-51` -- class `gemini` builds `NewGoogleModel`; `conf/models/google.json:2,9` provider "Gemini", class "gemini", chat models listed (e.g. gemini-3.8-flash) with `"thinking": {"default_value": true}`.
- `internal/entity/models/types.go:851-852,870-872` -- `ChatModel.ChatStreamlyWithSender` runs `withDefaults`, which sets `config.Thinking = &DefaultValue` (true) whenever the request left Thinking nil and `m.info.Thinking` is set (from the catalog, `internal/service/model_factory.go:273`). So Thinking is true by catalog default for every Gemini chat call that does not set it.
- Explicit setters: `internal/service/chat_pipeline.go:4723,4763` (dialog `llm_setting.thinking` and request config `thinking`), `internal/service/related_question.go:128`. `internal/service/ask_service.go:273` sets `Thinking: false` for ask.
- Not read: whether a Gemini instance with a key exists in the lab DB (no DB access allowed). Register RC-220 (line ~400, 10042) is a different Google defect (python stream error mapping), not this one.

FACTS: duplicate mechanism at `google.go:572-595`, identical at main and U0 HEAD; code path reachable from any Gemini chat model by catalog default Thinking=true. Register holds no entry for it (grep "google.go", "Thinking", "IncludeThoughts" in the register: no match; "Google" hits are the Python RC-220/RC-386 entries and the RC-213 note at line 3470).
OPEN: whether a Gemini provider instance is configured in the lab (needs a DB read); live behaviour is INFERRED from the API contract, not observed.

## 3. Design F3: comments credit the fork with the deferred `</think>` and the partial-tag carry

ANSWER: comment wrong. The fork has neither.

Go comments at U0 HEAD (`think_tag.go`, `chat_pipeline.go`):
- `think_tag.go:60-62` -- "It returns the deltas the fork's parser emits for the driver's `<think>` chunk, in order: a close deferred by earlier content (think buffer, marker), the buffered answer text, and the <think> marker ..."
- `think_tag.go:309-310` -- "FlushRemaining drains all remaining buffered text and handles deferred markers." (the "fork" credit sits on the neighbouring lines: `think_tag.go:187` "the fork's _think_delta_events", `:282` "the fork's `if state.in_think` guard").
- `think_tag.go:195-202` -- the partial-tag carry (`state.carry`, `tagPrefixLen`, `:169-183`); `:208-209` the `closePending` branch.
- `chat_pipeline.go:5092-5093` -- "finish drains the parser at the end of the stream (the fork's final flush order: think buffer, deferred marker, answer buffer, text after the close)".

Fork at `de13f98db` (`api/db/services/dialog_service.py`):
- `:4951-4955` -- `_ThinkStreamState` holds only `full_text`, `in_think`, `answer_buffer`. No carry, no think buffer, no pending-close field.
- `:5033-5034` -- looks for the complete `"<think>"` / `"</think>"` in the chunk; there is no partial-prefix carry, so a tag split across chunks (`<th` + `ink>`) is not recognised (`:5036-5037` strips only complete tags, the pieces are emitted as text).
- `:5062-5075` -- on `</think>` the fork emits the text before it and yields the `("marker", "</think>")` immediately when `in_think`; nothing is deferred; text after the close continues in the same loop.
- `:5077-5079` -- final flush is only the `answer_buffer`; there is no think buffer and no deferred marker.
- `git grep` for `think_buffer|close_pending|pending_close|pending_after|carry` in the file: no think-related hit (only unrelated "carry" prose).

What is fork-owned in Go and true: the cumulative-prefix removal (`:5024-5031`, RC-369), the answer-buffer batching by `min_tokens` and its flush on `<think>` (`:5010-5015, 5054-5057`).

FACTS: Go's `closePending`, `thinkBuffer`, `carry` are Go-only mechanisms; the "fork's" attribution in those comments is wrong. The behaviour differs from the fork (Go does not leak a split tag as visible text; the fork does), a divergence the register does not record.
OPEN: whether the Go deviation is a defect or an intended improvement (the design review F3 treats it as a pre-existing deviation to the register, not to U0-G); the prod behaviour for split tags was read from code, not run.

## Register check
- `grep -n -i "google|gemini|closePending|tagPrefixLen|think_tag"` on `docs/develop/production_bug_register.md`: no entry for check 2 or 3. Related, not the same: RC-369 (line 6394, cumulative-prefix), RC-213 (line 396), RC-220 (line 10042, Google stream error mapping), RC-386 (line 6471). Check 1 is RC-119's open Low item (line 2899).

## Impact checked
- `codegraph explore DatasetParserConfigBlock`; `codegraph callers DatasetParserConfigBlock`; `codegraph node UpdateConfig`; `codegraph callers lockAccessibleDatasetForUpdate` (in /home/jo/rf/ragflow_go).
- Reads: `fork_routes.go:440-830`, `dao/fork_profile.go:160-190`, `update.go:625-665`, `google.go:470-640`, `types.go:826-895`, `think_tag.go:55-210,300-316`, `chat_pipeline.go:5090-5095`, `genai@v1.54.0/types.go:3380-3421`.
- `cmp` of main vs U0 `internal/entity/models/google.go` (same).
- `git -C /home/jo/rf/ragflow_p1 grep` and `git show de13f98db:api/db/services/dialog_service.py` (awk line ranges 4948-5110).
- grep sweeps: `Thinking =`/`ThinkingConfig|IncludeThoughts` in `internal/`; register greps (RC-119/369/213, google, Thinking, partial-tag, deferred).
