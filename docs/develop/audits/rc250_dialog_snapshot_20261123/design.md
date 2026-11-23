# RC-250 design: the fork-chat turn runs on the dialog columns Go checked

Status: r1 (sol r1 APPROVE WITH CHANGES, F1-F8 applied; record at the end). Input: `enum.md` r1 (same directory). Scope: RC-250 only; RC-251 (reasoning predicates)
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

The turn then sees the values Go checked for every refusal-gating column, decoded the fork's way. Two shapes are
read differently by the two decoders, both on one snapshot and both fail closed: a column holding a JSON-encoded
string (Go's `JSONMap.Scan` unwraps it and checks the inner map; the fork's decode gives a `str`, and the first
`.get` fails the turn), and whitespace-only text (Go: nil; `python_value(" ")` raises → setup error). No new failure
state is added; the frame's size grows by the four texts (see U2).

## Units

### U1 (Go): capture the column text in the refusal read

- Input: the dialog id. Output: `*entity.Chat` as today, plus `dao.DialogColumnTexts` (a struct of four `*string`:
  the raw column text, nil for SQL NULL). The type lives in `dao` (or `entity`), never in `forkanswer`: `forkanswer`
  imports `forkquery/route`, which imports `dao` (`route/store.go:8`), so `dao` → `forkanswer` is an import cycle.
  The service maps it to the wire type in U2.
- `ChatSessionDAO` gets one method that runs the same single query as `GetDialogByID` and also selects the four
  columns' text into string fields (`SELECT dialog.*, prompt_config AS …_text, …`, scanned into a struct that embeds
  `entity.Chat`). `ChatCompletions` `:1246` uses it; the other six `GetDialogByID` callers are unchanged.
  `chatSessionStore` gains the method. Implementers: `dao.ChatSessionDAO` and `fakeSessionStore`
  (`chat_session_test.go:194`); `loggingStore` (`chat_fork_test.go:233`) and `datasetGate`
  (`chat_citation_feedback_test.go:17`) embed `*fakeSessionStore` and inherit it. The fake's texts are seeded raw
  strings, never a marshal of an `entity.Chat`.
- A dry-run probe (`Session(&gorm.Session{DryRun: true})`, precedent `internal/dao/file_object_test.go:283`) pins the
  SQL: one statement, the SELECT list with the four aliases, `id = ? AND status = ?` bound.
- A real-projection pin on the unit-tier SQLite harness (`setupChatListTestDB`, `internal/service/chat_list_test.go:14`,
  used with `dao.NewChatSessionDAO()` at `chat_session_test.go:585`): rows written by raw `Exec` with column texts
  `{"t": 1.0}`, an integer above 2^53, NULL and `""`, read back through the new method, texts compared byte for
  byte.
- Failure state: the query fails or finds nothing → the existing `Chat not found!` / error path, unchanged.

### U2 (Go): the frame carries the columns

- `forkTurnInput` gains `dialogColumns`; `AnswerFrame` gains `DialogColumns` (`json:"dialog_columns"`): an object with
  exactly `prompt_config`, `llm_setting`, `meta_data_filter`, `kb_ids`, each a JSON string (the column text) or null.
- Failure state: none new (no I/O). The four texts count toward the worker's 16 MiB request cap
  (`internal/forkquery/worker/frame.go:13`, `pool.go:349-351`): the existing over-cap failure is reached by a
  slightly smaller conversation than before.

### U3 (sidecar): read and apply

- `ANSWER_FIELDS` gains `dialog_columns` (a frame without it answers `boundary` `envelope_fields` from
  `fields(frame, ANSWER_FIELDS)`). `read_answer` validates the value with a new `read_dialog_columns`: the inner key
  set through `fields()` (wrong keys → `envelope_fields`, as the `tenant_defaults` precedent), each value `str` or
  `None`, else `BoundaryError("dialog_columns")`. Both before the first await; the worker stays.
  `turn["dialog_columns"]` carries it.
- `run_turn`, right after `get_by_id` and before the `llm_id` default, `merge_generation_config`, `reporting(...)` and
  the stream/non-stream branch: for each column, `setattr(dia, name, Dialog._meta.fields[name].python_value(text))` —
  the decode Peewee applies to a row read, NULL included (empty or NULL → `JSONField.default_value`, `{}` for all four
  columns, `kb_ids` included). A decode error is inside the setup `try` → `TurnError("setup")`.
- Every other `dia` column stays the fresh row's (enum "Other dialog columns"; none gates a refusal).
- Failure state: a malformed value → `boundary` `dialog_columns` (or `envelope_fields` for keys); decode error →
  setup error.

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
| P1 | Go | real projection (SQLite, raw `Exec`): texts `{"tts": false, "t": 1.0}`, an integer above 2^53, `""` | the method returns each text byte for byte; the frame's `dialog_columns` carries it unchanged |
| P2 | Go | real projection: `meta_data_filter` NULL | text nil; frame value null |
| P3 | Go | dry-run SQL of the U1 method | one statement, the SELECT list with the four aliases, bound `id`, `status` |
| P4s / P4n | Py | fresh row `prompt_config.tts = true`, frame text `{"tts": false}`; stream (`async_chat`) / non-stream (`rag_agent`) | the `dia` the entry receives has `tts` false (the race case) |
| P5s / P5n | Py | fresh `llm_setting` has `vision_rerank_id`, frame lacks it; body has `temperature`; both entries | `dia.llm_setting` = frame value merged with the body's generation config (order F-4) |
| P6s / P6n | Py | fresh `kb_ids` = [], frame `["kb1"]`; both entries | `dia.kb_ids == ["kb1"]` (F-6) |
| P7s / P7n | Py | fresh `meta_data_filter = {"method": "auto"}`, frame null; both entries | `dia.meta_data_filter == {}` (the field default) |
| P8 | Py | frame without `dialog_columns` / an extra or missing inner key / a number value | `envelope_fields` / `envelope_fields` / `dialog_columns`; worker stays |
| P9 | both | golden (`1.0`, > 2^53, JSON-encoded string, NULL, `""`, duplicate `kb_ids`); whitespace-only text stated as a decode error cell on the Python side | as U4 |

Mutation checks: drop the overlay (P4, P6 fail); overlay only inside the stream branch (P4n-P7n fail); apply it after
`merge_generation_config` (P5 fails); skip `meta_data_filter` (P7 fails); the DAO fills the texts by `json.Marshal`
of the decoded `JSONMap` (P1 fails); `python_value` replaced by `json.loads` (P7 fails on null).

Existing pins to update: `internal/forkanswer/contract_test.go:69` (frame key list),
`vision_sidecar/test_canonical_answer.py:847` (the `answer_frame` builder), `:886` (parsed keys), `:906-911`
(boundary cells), `:727` (the direct `run_turn` fixture).

## Deploy

Go and the sidecar change the frame key set together: an old Go frame fails the new sidecar's key check and vice
versa (`boundary` `envelope_fields`, worker stays). The sidecar is bind-mounted live
(`docker/compose.go-app.yml:30`, `:35`) and the pool respawns workers (`internal/forkquery/worker/pool.go:224-235`), so
a worker respawned after the main checkout changes runs the new sidecar against the old Go binary, and each fork turn
in that window fails after its question is stored. Order: build the Go binary first (from the worktree), then merge
into the main checkout and recreate api, ingestor and admin immediately, with no ingestion task RUNNING; the window
is the seconds between the merge and the recreate. Smoke: one stub-chat turn (`966f337e`) stream and
non-stream; the RC-241 stub turns unchanged; log scan `byte drift|traceback|panic`.

## Out of scope (recorded)

- RC-251 (reasoning predicates; no race).
- A soft-deleted dialog between the reads is still served (sidecar `get_by_id` has no status filter, enum Facts).
  The four columns now come from Go's `status = valid` read; the rest of the row is fresh.
- `tenant_id` read fresh for model resolution (enum "Other dialog columns"); no refusal reads it.
- A fresh column that becomes undecodable between the reads makes `get_by_id` swallow the error and the turn answers
  "Chat not found!" although Go's snapshot is valid (`common_service.py:306-318`). Fails closed; not new.

## Review record

- sol r1 (gpt-6.2-sol, 2026-11-23): Codex BLOCK; reviewer APPROVE WITH CHANGES after verification. F1 import cycle
  (type moved to `dao`), F2 real-projection pin, F3 both entries per pin, F4 boundary codes and pins to update, F5
  deploy order, F6 frame cap, F7 decoder differences, F8 decode-error wording: all applied after a check against the
  source (F1 at `route/store.go:8`, `contract.go:20`).
