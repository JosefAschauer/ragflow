# RC-250 design: the fork-chat turn runs on the dialog columns Go checked

Status: r0, for review. Input: `enum.md` r1 (same directory). Scope: RC-250 only; RC-251 (reasoning predicates)
waits on prod's contract decision and is not changed here.

## Hard facts (from `enum.md` r1, verified in this session)

- Four dialog columns gate refused features and are re-read fresh by the sidecar: `prompt_config`, `llm_setting`,
  `meta_data_filter`, `kb_ids` (enum F-1). Body and dataset rows already travel in the frame.
- Go's refusal read is `GetDialogByID` at `internal/service/chat_session.go:1246` (one query, `status = valid`).
  The same `*entity.Chat` reaches `forkRoute` and `forkTurn` unchanged.
- The sidecar's read is `DialogService.get_by_id` (`vision_sidecar/canonical_answer.py:594`), then `dia.llm_id`
  default (`:613-618`) and `merge_generation_config(dia, …)` (`:619`).
- The frame is checked by key set on both sides (`AnswerFrame`; `ANSWER_FIELDS`, `read_answer`
  `canonical_answer.py:778-797`). A frame shape error answers `boundary` and the worker stays (ANSWER.md).
- Go's `JSONMap`/`JSONSlice` re-encoding is lossy against the fork's `JSONField.python_value`
  (`json_loads` of the column text; empty → the field default) (enum F-5).

## Decision

Go sends the four columns **as the column text it read in the refusal query**, and the sidecar replaces those four
attributes on its loaded `dia` with the fork's own decode of that text. Rejected:

- Sidecar re-applies the refusals: a second implementation of `forkRefusals` in Python, and a refusal after the
  question is stored that reaches the client as `FailBoundary` (enum F-3).
- A version check (`update_time`): a new failure after the write, and it depends on every writer bumping the column.
- Re-encoding Go's `JSONMap`: lossy (F-5).

The turn then sees exactly the values Go checked for every refusal-gating column; no new failure state is added.

## Units

### U1 (Go): capture the column text in the refusal read

- Input: the dialog id. Output: `*entity.Chat` as today, plus `forkanswer.DialogColumns` (a struct of four
  `*string`: the raw column text, nil for SQL NULL).
- `ChatSessionDAO` gets one method that runs the same single query as `GetDialogByID` and also selects the four
  columns' text into string fields (`SELECT dialog.*, prompt_config AS …_text, …`, scanned into a struct that embeds
  `entity.Chat`). `ChatCompletions` `:1246` uses it; the other six `GetDialogByID` callers are unchanged.
  `chatSessionStore` gains the method; test fakes implement it.
- A dry-run probe (`Session(&gorm.Session{DryRun: true})`) pins the SQL: one statement, `id = ? AND status = ?` bound.
- Failure state: the query fails or finds nothing → the existing `Chat not found!` / error path, unchanged.

### U2 (Go): the frame carries the columns

- `forkTurnInput` gains `dialogColumns`; `AnswerFrame` gains `DialogColumns` (`json:"dialog_columns"`): an object with
  exactly `prompt_config`, `llm_setting`, `meta_data_filter`, `kb_ids`, each a JSON string (the column text) or null.
- Failure state: none new (no I/O).

### U3 (sidecar): read and apply

- `ANSWER_FIELDS` gains `dialog_columns`. `read_answer` validates it with a new `read_dialog_columns`: exact key set,
  each value `str` or `None`, else `BoundaryError("dialog_columns")` (before the first await, worker stays).
  `turn["dialog_columns"]` carries it.
- `run_turn`, right after `get_by_id` and before the `llm_id` default and `merge_generation_config`: for each column,
  `setattr(dia, name, Dialog._meta.fields[name].python_value(text))` — the fork model's own decode (empty or NULL →
  the field default, as a row read gives). A decode error is inside the setup `try` → `TurnError("setup")` (a corrupt
  column fails the same way the row read would).
- Every other `dia` column stays the fresh row's (enum "Other dialog columns"; none gates a refusal).
- Failure state: the frame value is malformed → `boundary` `dialog_columns`; decode error → setup error.

### U4 (both): golden and docs

- `vision_sidecar/testdata/answer_dialog_columns.json`: column texts that cover `1.0`, an integer above 2^53, a
  JSON-encoded string object, NULL, empty string, a `kb_ids` list with a duplicate. Go
  `TestDialogColumnsGolden` encodes them through U1's struct (as GORM scans `longtext`) and U2's frame and asserts the
  frame value equals the golden text byte for byte. Python `DialogColumnsTests` asserts `read_dialog_columns` accepts
  it and the decode equals `JSONField.python_value` of the same text.
- `ANSWER.md` (frame + key list), `CANONICAL.md` if it lists frame keys, the ledger line, and the RC-250 register
  entry.

## Pins (one per input shape × code path)

| Pin | Side | Input | Asserts |
|---|---|---|---|
| P1 | Go | row whose column text is `{"tts": false, "t": 1.0}` | frame `dialog_columns.prompt_config` is that text unchanged |
| P2 | Go | `meta_data_filter` NULL | frame value null |
| P3 | Go | dry-run SQL of the U1 method | one statement, bound `id`, `status` |
| P4 | Py | fresh row `prompt_config.tts = true`, frame text `{"tts": false}` | `dia.prompt_config` passed to `async_chat` has `tts` false (the race case) |
| P5 | Py | fresh `llm_setting` has `vision_rerank_id`, frame lacks it; body has `temperature` | `dia.llm_setting` = frame value merged with the body's generation config (order F-4) |
| P6 | Py | fresh `kb_ids` = [], frame `["kb1"]` | `dia.kb_ids == ["kb1"]` (F-6) |
| P7 | Py | frame `meta_data_filter` null | `dia.meta_data_filter == {}` (the field default) |
| P8 | Py | `dialog_columns` missing / extra key / a number value | `boundary` `dialog_columns`, worker stays |
| P9 | both | golden | as U4 |

Mutation checks: drop the overlay (P4, P6 fail); apply it after `merge_generation_config` (P5 fails); re-encode via
`JSONMap` in Go (P1, P9 fail); `python_value` replaced by `json.loads` (P7 fails).

## Deploy

Go and the sidecar change the frame key set together: an old Go frame fails the new sidecar's key check and vice
versa (`boundary`). One lab deploy: build Go with `build.sh`, then recreate api, ingestor and admin together, with no
ingestion task RUNNING (the sidecar is bind-mounted live). Smoke: one stub-chat turn (`966f337e`) stream and
non-stream; the RC-241 stub turns unchanged; log scan `byte drift|traceback|panic`.

## Out of scope (recorded)

- RC-251 (reasoning predicates; no race).
- A soft-deleted dialog between the reads is still served (sidecar `get_by_id` has no status filter, enum Facts).
  The four columns now come from Go's `status = valid` read; the rest of the row is fresh.
- `tenant_id` read fresh for model resolution (enum "Other dialog columns"); no refusal reads it.
