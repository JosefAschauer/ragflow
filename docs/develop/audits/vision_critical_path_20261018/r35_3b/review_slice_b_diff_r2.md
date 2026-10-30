I'll start with a CodeGraph impact check on `savedChatModelType`, then read the fix and the rest of the slice diff against that blast radius.Impact checked. `codegraph impact` and `codegraph query` for `savedChatModelType` returned no symbol. `codegraph explore` reports the name is not in the index, and `chat-settings.tsx` is marked changed since the last sync. The MCP explore call failed with `EACCES` on `.codegraph/writer.pid.*.tmp`. `rg` is the caller list: one production call, `chat-settings.tsx:130`, inside `onSubmit` and only when `nextValues.llm_id` is truthy (`chat-settings.tsx:127`). The function reads `stored.llm_id` and `stored.llm_setting.model_type` and calls nothing else. Tests are `chat-llm-setting-schema.test.ts:91-113`. No other production reference.

The fix is correct for the r1 defect and for create. `savedChatModelType` (`chat-llm-setting-schema.ts:107-117`) returns the stored `model_type` when `llmId === stored.llm_id` and the stored type is not `undefined`. Otherwise it returns the catalog value, or `'chat'` when that value is missing. An unchanged save therefore keeps `["chat","image2text"]` while the added-models row is `["chat","vision"]`. Create does not call this function. `use-create-chat.ts:41-43` posts `llm_setting: {}` and an `llm_id` that may be missing; `chat.go:256-258` fills a missing `llm_id` from the tenant, and `internal/entity/chat.go:29` always serializes `llm_id`. The settings panel then sees that id. With no stored type, the catalog token is what the fix specifies, and S2 expects `["chat","vision"]` (`chat-settings-save.test.tsx:286-313`). `useFetchChat`'s initial `{}` (`use-chat-request.ts:282`) has neither `llm_id` nor `model_type`. A falsy form `llm_id` skips the helper, and `mergeChatLlmSetting` still keeps a stored `model_type` because it is not a schema key.

`git diff a0728c5c7 d72c2fd82 -G model_type` names only the schema, `chat-settings.tsx`, and those two tests. The Go hunk normalizes `vision_rerank_id` and `vision_grounding_id` with `ModelType` constants. It does not write `llm_setting.model_type`.

S1 and S1x compare the whole stored map, whose `model_type` is `["chat","image2text"]` (`chat-settings-save.test.tsx:89`, `:143`), against a catalog fixture of `["chat","vision"]` (`:73`). Removing the keep branch fails those assertions. The Jest 30/30 and tsc runs were not re-executed here.

Findings

| # | severity | file:line | claim | evidence | fix | VERIFIED/SUSPECTED |
| --- | --- | --- | --- | --- | --- | --- |
| — | — | — | No defect. | Keep branch, create path, and the diff-wide `model_type` search, as above. | — | — |

Remaining risk

- A settings save with no stored `model_type`, including the first save after create, still stores the catalog token `["chat","vision"]` (S2). `resolveRESTLLMID` selects image2text only for the string `"image2text"` (`chat.go:1063-1068`). Pre-existing: the parent already assigned `findLlmByUuid(...)?.model_type || 'chat'`. The lab TCM row is covered because it already stores `["chat","image2text"]`.
- Changing `llm_id`, including picking the same model again, takes the catalog type, or `'chat'` when the id does not parse. The tree writes `model_id` (`model-tree-select.tsx`, leaf `id`), and `useFindLlmByUuid` resolves only a composite id. `TreeSelect` calls `onChange` on a click, so an untouched save does not take this path. Pre-existing on any id change.
- A stored `model_type` on an object that has no `llm_id`, while the form has one, would be replaced by the catalog token. Not a shape this GET or create returns (`llm_id` is non-null and always serialized). Not a regression of this commit.

Verdict: SHIP
