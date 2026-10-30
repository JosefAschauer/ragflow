# Review: lab model-type vocabulary split (r1, Grok grok-4.7, TIER regular, 2026-10-30)

Low finding applied (two extra cells). Raw review below.

I'll review the model-type resolution change read-only, starting with caller and impact analysis, then the fork rules and the new test.The helper is in place. Next I’ll trace callers and compare the string and list rules with the fork resolver.**SHIP.** The helper selects image-to-text for the catalog name `vision` and the stored name `image2text`, as a string or as a list item, and every other recognized shape still resolves as chat. Create and REST update are the only readers, and completion of an already stored chat does not consult this field.

## Impact checked

Codegraph CLI (`callers` / `impact`), plus the handler hop from source:

| Symbol | Callers | Impact |
|---|---|---|
| `llmSettingModelType` (`chat.go:409`) | `resolveCreateLLMID` (`chat.go:398`), `resolveRESTLLMID` (`chat.go:1063`) | Those two, `Create` (`chat.go:176`), `updateChatREST` (`chat.go:822`), `TestLLMSettingModelTypeReadsBothVocabularies` |
| `resolveCreateLLMID` (`chat.go:393`) | `Create` (`chat.go:207` and `chat.go:264`), the new test | `Create`, `handler/chat.go:170`, the create-path tests in `chat_rest_update_test.go` and `chat_vision_model_pairs_test.go` |
| `resolveRESTLLMID` (`chat.go:1058`) | `updateChatREST` (`chat.go:869`), the new test | `updateChatREST`, `UpdateChat` (`chat.go:813`), `PatchChat` (`chat.go:818`). Handler hop: `handler/chat.go:441` (`PatchChat`), `handler/chat.go:443` (`UpdateChat`) |

`updateChatREST` calls the resolver only when the request contains `llm_id`, and it passes the request `llm_setting` before the PATCH merge at `chat.go:892`. A stored `model_type` is used only when the client sends it back.

No other Go read of `llm_setting["model_type"]` exists. `internal/service/chat_pipeline.go` reads `llmModelConfig["model_type"]` (the resolved runtime config, for example `chat_pipeline.go:454`) and other `dialog.LLMSetting` keys (`stream`, `temperature`, `model_class`, and so on at `chat_pipeline.go:4386`). Completion of a stored chat is unchanged.

## Parity

Fork rule is `chat_api.py:621-626`. Go rule is `llmSettingModelType` plus `ModelTypeFromString` (`internal/entity/types.go:137-138`), which maps only `vision` and `image2text` onto `ModelTypeImage2Text` (bit 8, `types.go:35`; `HumanReadable` says `vision`, `String()` says `image2text`).

| Input | Fork | Go |
|---|---|---|
| `"vision"`, `"image2text"` | keep that string | `ModelTypeImage2Text` |
| `"chat"`, any other string (`embedding`, `vision_retrieval`, `""`) | `chat` | `ModelTypeChat` |
| list containing `vision` or `image2text` | lookup string `"vision"` | `ModelTypeImage2Text` |
| other list, missing key, non-list | `chat` | `ModelTypeChat` |
| nil map | `chat` | `chat` (`llmSetting["model_type"]` on a nil map is the zero value) |

The fork list arm assigns the literal `"vision"` even when the only matching item is `image2text`. In this repo those two names are one bitmask. ID lookup then checks `identity.modelType.Has(modelType)` (`model_factory.go:725`). That is the same acceptance set as the fork's id alias (`tenant_model_service.py:629-630`: `vision` and `image2text` accept each other). A row enrolled only as image-to-text now matches; a chat-only enrollment whose request carries `vision` fails closed. A row that already has both bits still resolves to the same id.

Non-string list items stay on chat. The fork uses equality (`"vision" in list`). Go does `fmt.Sprint` and then an exact `ModelTypeFromString` match. JSON list items are `nil`, `bool`, `float64`, `string`, `[]interface{}`, or `map[string]interface{}`. Only an actual string `vision` or `image2text` selects image-to-text. `vision_retrieval` does not: it is its own model type, and list membership is exact on both sides.

`[]string` is new for REST. The old REST switch handled `string` and `[]interface{}` only. HTTP JSON arrays decode as `[]interface{}`, which already recognized `image2text`. The shared helper also scans `[]string`, and the test covers that on both routes (`typed catalog list`).

The provider-instance second try (fork `chat_api.py:634-648`: chosen type, then `image2text`, then `chat`) is still absent. `ResolveInfo` (`model_factory.go:178`) and `resolveProviderInstanceModel` (`model_factory.go:877`) take the one type this helper returns. That remains the recorded out-of-scope gap.

## Tests

`TestLLMSettingModelTypeReadsBothVocabularies` drives both resolvers against `model-image2text-tools`, enrolled only as `ModelTypeImage2Text` (`chat_pipeline_test.go:1817-1819`). Catalog list, stored list, both strings, and `[]string{"chat","vision"}` must return that id. `["chat"]`, `"chat"`, and a missing key must fail. That is the switch the bug needs: dropping `vision` fails the catalog cells; always returning image-to-text fails the chat cells. I did not re-run the suite.

Untested, and safe on the code as written: a non-string list item, an unknown string such as `vision_retrieval`, an empty list, and a nil map. There is no positive cell that a chat-enrolled id still resolves when the type is chat. The negative cells already force those inputs off the image-to-text bit.

## Findings

| Severity | Location | Issue | Fix |
|---|---|---|---|
| Low, non-blocking | `internal/service/chat_llm_model_type_test.go:15` | No case for a non-string list item or for `vision_retrieval`. Both stay on chat (`fmt.Sprint` plus exact `ModelTypeFromString`; JSON scalars do not print as `vision` or `image2text`). | Optional pins: `[]interface{}{"chat", 1}` and `[]interface{}{"vision_retrieval"}` expect the image-to-text-only id to fail. |

## Verdict

**SHIP.** No behavior defect. The low row is extra coverage, not a change required before this lands.
