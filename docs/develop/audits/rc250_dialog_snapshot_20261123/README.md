# RC-250 implementation evidence (design r1)

Worktree `/home/jo/rf/ragflow_go-rc250`, branch `lab/rc250-dialog-snapshot`, base `4e1a5557b`. Implementation
commit `3d3b7deba`. Not deployed, not merged; no lab data touched.

## What changed

- U1 `internal/dao/chat_session.go`: `DialogColumnTexts` (four `*string`) and
  `ChatSessionDAO.GetDialogWithColumnTexts` (one SELECT: `dialog.*` plus the four columns aliased `*_text`,
  `id = ? AND status = ?` bound, scanned into a struct embedding `entity.Chat`). `chatSessionStore` gains it;
  `ChatCompletions` uses it for the completion's dialog read. The other `GetDialogByID` callers are unchanged.
  The test fake (`fakeSessionStore`) answers seeded raw strings (`dialogTexts`).
- U2 `internal/forkanswer/contract.go`: `AnswerFrame.DialogColumns` (`dialog_columns`, four keys, never
  omitted, null for NULL), `DialogColumnsOf(dao.DialogColumnTexts)`; `forkTurnInput.dialogColumns` →
  the frame (`internal/service/chat_fork.go`).
- U3 `vision_sidecar/canonical_answer.py`: `ANSWER_FIELDS` + `dialog_columns`, `DIALOG_COLUMNS`,
  `read_dialog_columns` (key set through `fields()` → `envelope_fields`; a value neither str nor None →
  `dialog_columns`), `apply_dialog_columns` (`Dialog._meta.fields[name].python_value(text)`), called in
  `run_turn` right after the `get_by_id` / "Chat not found!" check, inside the setup `try`, before the
  `llm_id` default and `merge_generation_config`.
- U4 `vision_sidecar/testdata/answer_dialog_columns.json` (golden), `vision_sidecar/ANSWER.md` (frame and the
  `dialog_columns` paragraph). `CANONICAL.md` lists no answer-frame keys (checked; unchanged).

## Shape table (input shape × code path → pin)

| Shape | Go DAO (SQLite real projection) | Go frame encode | Go forkTurn wiring | Py `read_answer` / `handle` | Py `run_turn` stream (`async_chat`) | Py `run_turn` non-stream (`rag_agent`) | Py decode (real `JSONField`) |
|---|---|---|---|---|---|---|---|
| float `1.0`, int > 2^53, `""`, duplicate kb id | P1 | P1, P9 golden | wiring pin (`t: 1.0`, duplicate kb id) | P9 host (golden accepted) | — | — | P9 decode (float stays float, int exact, `""` → `{}`) |
| SQL NULL | P2 | P2, P9 golden | wiring pin (`meta_data_filter` nil → null) | P9 host | P7s | P7n | P9 decode (`{}`) |
| JSON-encoded string | — (Go scan unwraps; out of DAO scope) | P9 golden | — | P9 host | — | — | P9 decode (stays `str`) |
| status not valid | real projection "status not valid", P3 (bound `status`) | — | — | — | — | — | — |
| SQL text of the read | P3 (dry run, MySQL dialect: one statement, four aliases, bound `id`/`status`, same FROM/WHERE/ORDER/LIMIT as `GetDialogByID`) | — | — | — | — | — | — |
| fresh `tts` true, frame `{"tts": false}` | — | — | — | — | P4s | P4n | — |
| fresh `vision_rerank_id`, frame lacks it, body `temperature` | — | — | — | — | P5s | P5n | — |
| fresh `kb_ids` `[]`, frame `["kb1"]` | — | — | — | — | P6s | P6n | — |
| frame without `dialog_columns` / extra key / missing key / non-object | — | — | — | P8 → `envelope_fields` (read_answer; handle: worker stays, `retire` false) | — | — | — |
| value a number / an object | — | — | — | P8 → `dialog_columns` (read_answer; handle: worker stays) | — | — | — |
| whitespace-only text | — | — | — | — | setup error (`TurnError("setup")`, `JSONDecodeError`) | — | P9 decode → `JSONDecodeError` |

Pin locations: P1/P2 `internal/service/chat_fork_dialog_columns_test.go` `TestGetDialogWithColumnTextsRealProjection`;
wiring `TestForkTurnFrameCarriesDialogColumns` (same file); P3 `internal/dao/chat_session_dialog_texts_test.go`;
P9 Go `internal/forkanswer/contract_test.go` `TestDialogColumnsGolden`; P4–P7 `RunTurnTests.test_p4…test_p7` and
`test_an_undecodable_column_text_is_a_setup_error`; P8 `AnswerFrameTests.test_refusals`,
`HandleValidationTests.test_request_errors_answer_boundary`; P9 Py `DialogColumnsTests` (host),
`DialogColumnsDecodeTests` (lab runtime), all in `vision_sidecar/test_canonical_answer.py`.

Existing pins updated: `contract_test.go` `TestAnswerFrameEncode` (key list + all-null `dialog_columns`),
`chat_fork_test.go` `TestForkTurnFrame` (frame key count 11 → 12, not in the design's list),
`test_canonical_answer.py` `answer_frame` builder (+ `dialog_columns()` helper), `test_valid_frame`,
`test_refusals`, `RUN_TURN_PROBE` (fresh row differs in all four columns; `db_models` module; entry captures), and the
answer-worker launcher's dialog fake: its `grounding-off` llm_setting moved into the frame's `dialog_columns`
(`test_inv199a_a_stream_turn_announces_its_bound_and_a_non_stream_turn_none`), since llm_setting is now the frame's.

## Commands and results

| Command | Result |
|---|---|
| `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision bash docker/go-lab-test.sh ./internal/service/... ./internal/dao/... ./internal/forkanswer/...` (baseline at `4e1a5557b`) | exit 0; 16 packages ok |
| same, after the change | exit 0; 16 packages ok (service, service/{chunk,dataset,document,file,graph,nav,nlp,wikisearch,youcom}, dao, dao/{locktest,transaction}, forkanswer, deepdoc/native, deepdoc/native/croptest) |
| same packages `-run 'DialogColumns\|ColumnTexts\|ForkTurnFrame\|AnswerFrameEncode' -v` | exit 0; PASS: RealProjection (P1, P2, status), ForkTurnFrameCarriesDialogColumns, ForkTurnFrame, SQLOnMySQL (P3), AnswerFrameEncode, DialogColumnsGolden (values, empty) |
| native pins before the run: `strings liboffice_oxide.so` = 0.1.16, pdf_oxide v0.3.73 in `build-u2adm` (= go.mod) | match |
| `gofmt -l internal/service internal/dao internal/forkanswer` | empty |
| host `python3 -B -m unittest test_canonical_answer` (in `vision_sidecar/`) | Ran 120, OK (skipped 71: lab-runtime classes) |
| host `python3 -B -m unittest test_canonical_answer test_answer_stub test_w2a_step0` | Ran 228, OK (skipped 71) |
| lab runtime: `ragflow-go-lab-app:local`, the README's mounts given explicitly with `/sidecar` = the worktree's `vision_sidecar` (read-only; `--network none`), `-B -m unittest -v test_canonical_answer`; inside, `'dialog_columns' in ca.ANSWER_FIELDS` printed `True` from `/sidecar/canonical_answer.py` | Ran 120 in 566 s, OK (skipped 3: `LabDatabaseTests` ×2, `LabTenantDefaultsTests`, need the lab DB network and secret) |
| `pyright --project vision_sidecar/pyrightconfig.lab.json` in the worktree | 6 errors, all unresolved imports (`minio`, `docling`, `pypdf`, …) because the worktree has no `.runtime/vision/site-packages` |
| same config with `extraPaths` site-packages pointed at `/home/jo/rf/ragflow_go/.runtime/vision/site-packages` (temporary copy in `vision_sidecar/`, removed) | 32 source files, 0 errors, 0 warnings (main checkout: 32 files, 0/0) |
| `python3 -B vision_sidecar/vendor_tool.py verify` | exit 0, `verified: true`, 1371 files (vendor tree untouched); rerun last: `verified: true`, no `__pycache__`/`.pyc` under `vision_sidecar` |
| `go-lab-test.sh ./internal/handler/... ./internal/server/...` (the handler's answerers receive the frame) | exit 0; handler, handler/components_testpkg, server, server/{api,bootstrap,config,deepdoc} ok |
| `go-lab-test.sh` service, dao, forkanswer, handler, server `-v` (final tree) | exit 0; 23 packages ok; 3547 top-level `--- PASS`, 0 `--- FAIL`, 1 `--- SKIP` (`TestCreateDataset_ParseTypePipelineIgnoresParserID`: needs canvas seed data, pre-existing) |
| lab runtime `DialogColumnsDecodeTests` + `DialogColumnsTests` after the decode probe moved onto a real `db_models.Dialog` instance (fresh values set, then overwritten) | Ran 4, OK |

## Mutation checks (each applied to the committed tree, run, then `git checkout --`; status clean after each)

| Mutant | Run | Failing pins |
|---|---|---|
| M1 drop the overlay (`apply_dialog_columns` line removed) | lab `RunTurnTests` + `DialogColumnsDecodeTests` | P4s, P4n, P5s, P5n, P6s, P6n, P7s, P7n, undecodable cell, `test_generation_keys…` |
| M2 overlay only in the stream branch, before its `try` | lab | killed, but not by a named pin: the probe process exits with a traceback from `run()` (`setUpClass` error), presumably the undecodable cell raising outside the route's `try`; M2b is the variant that reaches the pins |
| M2b overlay only in the stream branch, inside its `try` | lab | P4n, P5n, P6n, P7n (and P5s: the overlay is then after the merge), undecodable cell |
| M3 overlay after `merge_generation_config` | lab | P5s, P5n, `test_generation_keys…` |
| M4 `meta_data_filter` skipped | lab | P7s, P7n; `DialogColumnsDecodeTests` setUpClass (attribute missing on the earlier namespace probe); rerun on the real `Dialog` probe: `test_the_decode_is_the_goldens` (values, empty), `test_the_decoded_types` |
| M5 DAO fills `prompt_config` text by `json.Marshal` of the decoded `JSONMap` | Go | P1 |
| M6 `python_value` → `json.loads` | lab | P4–P7 (null → `TypeError` setup error) and every other RunTurn cell; `DialogColumnsDecodeTests` setUpClass |
| M7 no value-type check in `read_dialog_columns` | host | P8 `test_refusals` (`dialog_columns` cells ×2), `test_request_errors_answer_boundary` |
| M8 status filter dropped from the DAO read | Go | P3, real projection "status not valid" |
| M9 `COALESCE(meta_data_filter, '')` | Go | P2, P3 |
| M10 `forkTurn` sends empty texts | Go | `TestForkTurnFrameCarriesDialogColumns` |
| M11 `DialogColumnsOf` maps `kb_ids` from `prompt_config` | Go | P9 golden, P1, P2, wiring pin |

Mutant driver: session scratchpad `mutate.py` (not committed); logs in the session scratchpad `mut/`.

## Not verified / open

- Not run: the integration and e2e tiers, `LabDatabaseTests` / `LabTenantDefaultsTests` (lab DB network), a real
  MySQL read of `GetDialogWithColumnTexts` (P3 pins the MySQL SQL by dry run; P1/P2 run on SQLite), a stub-chat
  turn through the deployed stack. The deploy order and smoke are the design's "Deploy" section.
- Fixed in `91ff4bd14` and `81dd48983`: the two drivers that call `run_turn` directly with a turn they build
  (`vision_sidecar/harness/w2a_step0.py` and the revendor gate-8 recorder
  `audits/vision_critical_path_20261018/s3b/record_answer_shapes.py`, bound over it by the `revendor_r36/gate8`
  compose files) read the four column texts in `go_rows` and set `dialog_columns` on every turn. `test_w2a_step0`:
  98 OK; neither driver's DB read is exercised by a test (they need the lab DB).
- `JSONField.python_value` returns the class-level `default_value` dict for empty or null text, the same shared
  object a Peewee row read of NULL gives; unchanged fork behaviour.
- The register entry is written with the deploy (RC-250 in `production_bug_register.md`).
- The `run_turn` pins (P4–P7) apply the overlay to a namespace dialog in the scripted probe; the real-`Dialog`
  setattr/read-back is pinned only by `DialogColumnsDecodeTests`.
- `docs/develop/go_lab_rebase_prompt.md`: L80 added (`91ff4bd14`).

## Code review

- gpt-6-astra r1 (one narrow pass on the wire contract, 2026-11-23): SHIP WITH CHANGES. Verified clean: the SELECT
  runs read-only on lab MySQL 8 (29 dialog columns + 4 aliases, no collision; alias = source on every valid row),
  byte fidelity through the frame and `python_value`, placement in `run_turn` for both entries, one Go frame
  producer. F1 (Low): the gate-8 recorder lacked `dialog_columns`; fixed in `81dd48983`. Record: session scratchpad
  `rc250_code_astra_r1.md`.

## Deploy

2026-11-23 12:05Z.

- Preflight: 0 active `ingestion_task` rows (COMPLETED 142, FAILED 14, STOPPED 4). `task` rows below 1: 31
  `artifact_enrichment` at progress -1 (failed, not running) and the 3 idle `visual_graph_due` markers.
- Binary: sha256 `fd2165c37ee5c476`, built with `build.sh --go` in the offline builder (root `build-u2adm`, output
  `bin-rc250`), linker Ubuntu LLD 20.1.8, from the worktree at `0eb2ab51d` (code equal to the merge). `--api`,
  `--ingestor` and `--admin --help` print usage inside `ragflow-go-lab-app:local` (`deploy/help--*.txt`, exit 1 as
  expected). Build log `deploy/build.txt`.
- Merge `7af71ad69` into the main checkout (12:05:51Z), then at once:
  - the previous binary backed up as `ragflow-go-lab/backups/ragflow_server.pre-rc250-20261123T120551`
    (`11955eef`);
  - the new binary written and renamed into `build/bin`;
  - api, ingestor and admin recreated with `--no-deps --pull never --force-recreate` (started by 12:06:03Z).
- In each container: binary `fd2165c3`, `/sidecar/manifest.json` sha256 equal to the repo's (`a936171684021883`),
  `canonical_answer.py` with `dialog_columns`, `vendor_tool.py verify` → verified, 1371 files, 0 restarts.
- Stub smoke (`e2e_rc250.py`, `e2e_after/`): stream and non-stream turn on chat `966f337e`, both http 200 with the
  stub's answer, 5 stub requests each; api `fork answer turn` outcome `final`, no refusals, `retire` false. This runs
  `GetDialogWithColumnTexts` on MySQL through GORM, the frame's `dialog_columns` and the overlay on both entries
  (closes the "real MySQL read" and "deployed turn" gaps above). The race itself is pinned by unit tests only.
- Retrieval smoke 3/3 (Psychology, music, TCM): http 200, code 0, 30 chunks each (`deploy/retrieval_smoke.txt`).
- Logs since the recreate (`deploy/logs_*.txt`): api 66, ingestor 53, admin 40 lines; 0 `byte drift|traceback|
  panic`, 0 error lines.
- Rollback: restore the backup into `build/bin` (write and rename), revert the merge, recreate the three services.
