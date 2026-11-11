# WP9 acceptance

## Deploy (2026-11-11 09:13 UTC)

- Tree: main `b2a066c67` (merge of `lab/wp9-eval` tip `0606c34e2`, U1-U12, onto `dfa04ebd3`). The `vision_sidecar`
  diff is 30 new or non-vendor files; `vendor_tool.py verify` is true after the merge (its two missing local imports
  predate WP9). No entity change; `internal/dao` gains only a read (`DocumentIngestionStatus`). So no `--migrate` and
  no DB backup.
- Preflight (merge at 07:0x and again before the recreate): `ingestion_task` holds only COMPLETED (137, the latest
  4.6 h before the deploy), FAILED (13) and STOPPED (4). `task` rows with a non-empty `task_type` and
  `0 <= progress < 1`: two `visual_graph_due` markers ("a document purge", progress 0, untouched for 14 h and 37 h);
  no `artifact_enrichment` row.
- Build: `build.sh --go` in the offline builder, root `ragflow-go-lab/build-budget`. Binary `f3858e4e4849ad3d…`
  (kept as `build-budget/bin/ragflow_server.wp9-main-b2a066c6-f3858e4e`). In the app image, `--api`, `--admin`,
  `--ingestor`, `--syncer`, `--fork-abstain=export` and `--fork-abstain=ab` with `--help` each printed their usage
  and exited 1.
- Config: the three blocks of `wp9_lab_config.yaml` (`eval_store`, `probe`, `abstain`) added under `fork_sidecar:`
  after `answer:` in `/home/jo/rf/config_go/service_conf.go-lab.yaml`, written in place (same inode). Backup:
  `ragflow-go-lab/backups/service_conf.go-lab.yaml.pre-wp9-20261111T072652`.
- Store: `/home/jo/rf/ragflow-go-lab/eval-store` created 0:1000, mode 0750, on ext4; bound rw into api and ingestor
  at `/ragflow-go/eval-store` by `docker/compose.go-app.yml`.
- Install: old binary `a9f3300f25f8854f…` backed up as `ragflow-go-lab/backups/ragflow_server.pre-wp9-*`; new binary
  copied and renamed into `build/bin/ragflow_server`; `up -d --no-deps --pull never --force-recreate api admin
  ingestor` at 09:13:34Z. The api container reports sha `f3858e4e…`; all three running, 0 restarts.
- Start: the api logged the `fork_sidecar` config with all three blocks, "fork probe workers started" (1), and
  "fork worker ready" for canonical-validate, -admit, -query, -probe (27 s, 1.56 GB RSS) and -answer.
- Smoke (`revendor_r34_step3a/datastep/smoke.sh 2026-11-11T09:13:34Z`): TCM, Psychology, music and TCM-rerank all
  HTTP 200, code 0, 30 chunks. Log scan for `byte drift|traceback|panic`: 0 in api, admin and ingestor.

## U13 acceptance cells (run 2026-11-11 12:36-12:47 UTC)

Design: `wp9_design.md` §6, refined for A-abstain by `wp9_u11_design.md` §6. Evidence: `wp9_acceptance/` (one folder
per cell, plus `setup/`, `smoke/`, `cleanup/` and the scripts in `scripts/`, adapted from WP3's kit). Requests carry
no token; no token was created. The binary is the Deploy section's build of `b2a066c67` (`f3858e4e…`, sha256 inside
the api after the recreate). The checkout at run time was `4ca12d405`, which adds only the chat-stub change (the stub
container was recreated with it before this run).
No code or config was changed. Every LLM role was the chat stub (`lab-chat-stub@chat-stub@OpenAI-API-Compatible`) in
`script` mode; embeddings went to the local Jina forwarder. No paid model was called (see "Not verified" for how
far that is shown).

| Cell | Result | Evidence |
|---|---|---|
| A-cov | PASS | `wp9_acceptance/a_cov/` |
| A-eval | PASS | `wp9_acceptance/a_eval/` |
| A-restart | PASS | `wp9_acceptance/a_restart/` |
| A-mem | PASS, with a measurement deviation (no `memory.peak` on this kernel) | `wp9_acceptance/a_mem/` |
| A-r9 | PASS | `wp9_acceptance/a_r9/` |
| A-abstain | NOT RUNNABLE for steps 2-3 (no candidates, no IMAGE2TEXT stub); steps 1, 4, 5 and 6 PASS on zero candidates | `wp9_acceptance/a_abstain/` |
| Post-deploy smoke | PASS | `wp9_acceptance/smoke/` |
| WP3 A-search (open cell) | PASS | `wp9_acceptance/a_search/`; addendum in `wp3_acceptance.md` |

### Throwaway (`setup/`)

- Dataset `3b571ebd…` (`wp9acc-brennholt-1794400606`) from WP3's `ds_create.json` (fork profile, Docling,
  `enable_vision_rag`, `symbol_domain: tcm`), only the name changed.
- Document `a7f84dde…`, `brennholt_ledger.pdf`, one page, 1.1 KB. It was generated with the standard library
  (scratchpad `wp9acc/make_pdf.py`, not checked in). Its known sentence is "The lighthouse keeper of Brennholt counted
  exactly fifty-three grey herons on the second morning of November." It also has one chemistry-map form,
  "hydrogen peroxide" (concept `h2o2`). A word-boundary check against `chemistry.json` found no other concept name
  or form in the text, so `h2o` ("water") and the other 30 concepts are absent.
- Preflight at 12:36:46Z (`setup/preflight.txt`): 0 active `ingestion_task`; 0 `task` rows with a non-empty type
  other than `visual_graph_due` and `0 <= progress < 1`; 0 `forkindex` keys in kvrocks. Ingest at 12:36:46Z;
  COMPLETED at 12:38:38Z with 1 chunk and 1 text point in `qdrant-go` (`setup/parse_done.txt`).
- Chat `8fecb352…` (stub model, the throwaway, `llm_setting {}`, so no multimodal grounding is requested; no
  rerank) and search app `b0b787c6…`. Creating the chat before the parse finished answered 102 "doesn't own parsed
  file", as designed.
- The scripts send `{"symbol_map":"chemistry"}` explicitly. The profile's `symbol_domain: tcm` would otherwise
  select the 110 KB tcm map.

### A-cov: PASS

- `POST /datasets/<kb>/coverage {"symbol_map":"chemistry"}` at 12:39:02Z. `GET` was polled every 3 s and reached
  `done` 32/32 at 12:39:26Z, about 24 s (`a_cov/coverage_poll.txt`).
- Result (`a_cov/coverage_get.json`): summary covered 1, absent 31, weak 0, unprobed 0; top-level
  `failed_queries 0`. `h2o2` is covered with `best_rank 1`. `h2o` and every other concept are absent with
  `failed_queries 0`.
- Pool use: a successful worker call writes no info line. The api window holds only the 10 `HTTP request` lines and
  0 `fork query worker call failed`, `refus`, `panic` (`a_cov/api_window_counts.txt`). The direct evidence is CPU
  ticks (`a_cov/worker_ticks_{before,after}.txt`). `canonical_probe` utime went from 2466 to 2979, stime from 143
  to 160. `canonical_query`, `-answer`, `-admit` and `-validate` are unchanged, so no interactive-pool call was made.
  (Each tick file also lists the scan's own shell, at 0 ticks; ignore that line.)

### A-mem: PASS (deviation: sampled `memory.current`)

- **Deviation:** `/sys/fs/cgroup/memory.peak` does not exist in the api container: the host kernel is 5.15, and
  cgroup v2 added `memory.peak` in 5.19. In its place:
  - the api cgroup's `memory.current` was sampled every 0.5-1 s over the whole window;
  - `memory.events` was read before and after;
  - each process's `VmHWM` (lifetime peak RSS) was read before and after.
  A spike shorter than the sampling interval would not show in the samples. The VmHWM sum below bounds the
  resident peak independently of the sampling.
- Window 12:40:10.5-12:40:36.7Z (`a_mem/window_*.txt`). Three calls started together:
  - a second chemistry coverage run;
  - one interactive `/retrieval` (HTTP 200 in 0.42 s, the throwaway chunk first);
  - one streamed chat turn in a script stub run (2.6 s; `fork answer turn` outcome `final`, refusals `[]`).
  The coverage run then finished at 12:40:34Z, `done` 32/32, with the same summary as A-cov. The chat answer is the
  stub's text: `WP9-STUB-ANSWER-A-MEM: … [ID:0]`. The stub matched `reply 0` on "fifty-three grey herons", which
  only the chunk carries, so the prompt carried the chunk (`a_mem/stub_transcript.jsonl`, `stub_bodies.jsonl`).
- Numbers (`a_mem/summary.txt`, `memory_current_samples.txt`, `hwm_*.txt`):
  - highest sampled `memory.current`: 5,317,464,064 B = 5,071 MiB at 12:40:31.9Z (49 samples);
  - sum of every process's VmHWM after the window, an upper bound on concurrent resident memory: api 356,700 kB,
    probe 1,526,684, query 2,000,224, admit 1,505,940, validate 71,000, answer 1,560,616 = 7,021,164 kB = 6,857 MiB;
  - budget 11,264 MiB; `memory.max` 12,884,901,888 B.
- No OOM and no kill: `memory.events` reads `oom 0 oom_kill 0` before and after. The window has 0 `rss`, `oom` or
  `kill` lines, and every worker kept its pid.
- G1 sizing input: one probe worker ran a 32-concept coverage in about 24 s (about 0.75 s per concept, one chunk
  dataset).

### A-eval: PASS

- R5 `PUT gold_cases`: one managed case ("How many grey herons …", gold `brennholt_ledger.pdf` p.1) answered code 0
  and the stored case. R10 `POST /eval/citation_feedback` `correct` (doc, page 1, index 0) answered
  `fb-1794400860908`. R4 then lists `managed 1`, `gold_set 2`.
- R6 → R7 `done` 2/2 in about 3 s (`a_eval/eval_get.json`). Both cases: recall, page_recall, doc_recall and mrr 1.0,
  `top_docs ["brennholt_ledger.pdf"]`, no false positives, no error. Summary `n 2`, `mean_doc_recall 1.0`,
  `cases_with_false_positive 0`.

### A-restart: PASS

- Preflight at 12:41:31Z (`a_restart/preflight.txt`): 0 active ingestion tasks, 0 active `task` rows, stub idle.
- `docker compose -f docker/compose.go-app.yml -p ragflow-go-app up -d --no-deps --pull never --force-recreate api`
  exited 0. The container id changed (`34943f8f…` started 09:13:41Z → `9c1203d1…` started 12:41:40Z, 0 restarts),
  and the binary is still `f3858e4e…` (`a_restart/api_container_*.txt`).
- All five pools were ready by 12:42:10Z: validate, admit, query, probe and answer, after 27-29 s of import
  (`a_restart/ready.txt`).
- R7 and R3 after the recreate equal their answers before it, field for field. Both are `done`, with the original
  `started_at` and `finished_at`. R3 without `symbol_map` answers the same persisted run. R4 still lists managed 1
  and gold_set 2.
- The sha256 of every store file is unchanged (`a_restart/store_hashes_*.txt`).

### A-r9: PASS

- A streamed chat turn in script run `wp9-a-r9-124231` returned the stub's text as the answer, with a reference
  holding the throwaway chunk (`a_r9/chat_sse.txt`).
  - The turn log reads outcome `final`, refusals `[]`.
  - The stub saw 2 requests, both `reply 0`: the answer (streamed) and the fork's faithfulness check (non-stream).
- `GET` session → assistant message `28b84d26…`. R9 `POST …/messages/<msg>/citation_feedback {"verdict":"correct",
  "citation_index":0}` answered `fb-1794400955197`. The journal grew from 1 to 2 lines (`a_r9/journal_after.txt`).
  The new line has:
  - source `citation_feedback`, `dialog_id`, `session_id` and `message_id`;
  - `citation.doc_id a7f84dde…`, `doc_name brennholt_ledger.pdf`, `dataset_id` the throwaway, `page 1`;
  - `user_id` and `tenant_id` = the caller `18ae692a…`.
- G5 (stored reference keys): the stored assistant reference chunk carries both `image_id` and `display_image_id`,
  both empty for this text chunk (`a_r9/stored_reference_keys.txt`).

### A-abstain: NOT RUNNABLE for steps 2-3; the rest PASS on zero candidates

The commands ran in the api container (`-f /ragflow-go/lab-conf/service_conf.yaml --log-level info`); both api and
ingestor mount the store. They ran inside a script stub run with no replies and no default, so any model request
would have been recorded as a miss.

- Step 1, export: exit 0, "exported 0 candidates from 1 document(s)", in 42.8 s for one document (G-f input;
  a second export took 39.7 s). The S4 file `artifact_gold/<kb>.json` is `{"dataset_id": …, "records": []}`. R8
  answers summary total 0 and `ab_result null` (`a_abstain/export1_out.txt`, `export3_out.txt`, `store_files.txt`,
  `r8_resp.json`).
- Step 4, lock: a second export started 3 s after the first answered `fork-abstain: abstain_busy: another export or
  A/B holds the lock of dataset …`, exit 1, before any spawn (`a_abstain/export2_concurrent_out.txt`).
- A/B with `--model lab-chat-stub@…`: "No labelled abstain candidates … run ragflow_server --fork-abstain=export and
  label them first.", exit 1. This is flow step 4, which comes before the model check (`a_abstain/ab_out.txt`).
- Step 5: the stub recorded 0 requests (`a_abstain/stub_end_summary.json`). Step 6: 0 `byte drift|traceback|panic`
  in the four command outputs and the api window.
- Steps 2-3, in the fixed shape:
  - UNIT: U13 acceptance data (U11 gaps G-b, G-g), not a code unit.
  - VERDICT: NOT RUNNABLE.
  - REASON:
    - A one-page text PDF with `artifact_enrichment_enabled: false` yields no abstain candidates, so there is
      nothing to label and no A/B input.
    - The tenant has no IMAGE2TEXT model on the stub: `lab-chat-stub` is `model_type 1` (chat). The only IMAGE2TEXT
      model is `qwen/qwen3-vl-235b…` on openrouter.ai, which is paid and not in `abstain.endpoints`.
    - Making the cell runnable needs a candidate-yielding fork dataset (figures grouped by the parser) and an
      IMAGE2TEXT model row on the stub. Both are lab data changes outside this run's authority.
  - EVIDENCE: `a_abstain/export1_out.txt` ("exported 0 candidates"), `a_abstain/ab_out.txt`, the `tenant_model`
    query (stub `model_type 1`).
  - SCOPE: lab data only (a dataset that yields candidates, plus a stub IMAGE2TEXT model row). No code.

### Post-deploy smoke and log scan: PASS

- `revendor_r34_step3a/datastep/smoke.sh 2026-11-11T12:41:40Z` (`smoke/smoke_out.txt`): ready 5; TCM 8.7 s,
  Psychology 4.2 s, music 2.1 s and TCM-rerank 29.8 s (top 0.9958), all HTTP 200, code 0, 30 chunks.
- `byte drift|traceback|panic`: 0 in api (since its recreate), admin and ingestor (since 09:13:34Z), and 0 in each
  cell's saved api window (`smoke/log_scan.txt`). The recreate dropped the old api container's log (09:13-12:41);
  only the saved cell windows from that span were scanned.

### Cleanup proof (`cleanup/`)

- Deleted with code 0, in this order: both chat sessions, the chat, the search app, the document (`deleted 1`) and
  the dataset (`success_count 1`). `DELETE /chats` only soft-deletes the dialog (`status 0`, like the older lab
  throwaways), so the row was then deleted by SQL; 0 rows after (`cleanup/dialog_row.txt`).
- `cleanup/verify.txt` at 12:46:41Z:
  - 0 rows in `document` (by kb and by id), `knowledgebase`, `fork_dataset_profile`, `fork_document_config` (by kb
    and by doc), `fork_object_inventory`, `task`, `ingestion_task`, `file2document`, `file` (by name), `conversation`,
    `api_4_conversation`, `conversation_message` (both sessions) and `search`;
  - `api_token` for the tenant: 2, as before (none created);
  - `qdrant-go` 0 text points for the kb (1 before the delete), and the vision collection 404 before and after;
  - MinIO: no `<kb>/` prefix and 0 `xl.meta`;
  - 0 kvrocks keys naming any of the ids, and 0 `forkindex` keys.
- Operation logs (`cleanup/log_tables.txt`): the API deletes left 5 `ingestion_task_log` rows (task `9d8fe62d…`) and
  1 `pipeline_operation_log` row (`2144a03f…`, the document and kb). The document delete logged "ingestion log run
  deletion … before 5, after 5, deleted_runs 0, reason document_event_cap". These rows were deleted by SQL at
  12:51:35Z; 0 after. `file` rows for the dataset folder name: 0.
- Eval store: empty at the 09:13 deploy and when this run started, so every entry was this run's. The listing before
  removal is in `cleanup/pre_delete.txt`. After removal it holds only `.`. The stub is idle (`active null`). The
  stub's transcripts stay under `.runtime/chat-stub/transcripts/` as harness logs.

### Not verified

- The api cgroup's true peak between samples (see A-mem). VmHWM bounds resident memory, not page cache or tmpfs.
- No paid call is shown by configuration and by the stub transcripts, not by egress logs:
  - the chat has `llm_setting {}`, so no grounder runs (`_multimodal_final_answer_enabled`), and no rerank;
  - every stub run's request count matches the cells' LLM calls;
  - the egress forwarders write no per-connection line, so their logs are empty for the window
    (`a_mem/egress_window.txt`), including the Jina forwarder that served the embeddings.
- A-abstain steps 2-3 (above), so U11 G-a (crop inventory coverage) stays open.

### Findings (no code changed)

- WP3's agentbot run left the kvrocks key `agent:run:df6e58ba…-b6609bf6…` after its canvas and session were deleted.
  It belongs with WP3's open lab finding on agentbot sessions surviving an agent delete.
- Deleting a document and its dataset keeps that document's `pipeline_operation_log` row and its `ingestion_task_log`
  events (above). Whether upstream intends this has not been checked. Throwaway sweeps must count both tables:
  WP3's `verify.txt` did not. WP3's throwaway still has 1 `pipeline_operation_log` row and 4 `ingestion_task_log`
  rows (read only; not deleted here).
- `GET /chats/<id>/sessions/<sid>` returned the messages without a `reference`, although the stored assistant
  message has one. Seen only; not an A-r9 condition.
- `--fork-abstain` logs "Database connected and migrated successfully" even though it runs without migrate. The line
  comes from `dao.InitDB` (`internal/dao/database.go:427`), which prints it whether or not migrate is on.
- The four abstain command outputs had their configuration dump removed in the evidence copy (it names service
  users). The result and exit lines are unchanged.

## Main agent's decision (2026-11-11)

- **A-mem: accepted.** The kernel (5.15) has no `memory.peak`. The VmHWM sum, 6,857 MiB, bounds the window's
  resident peak without depending on the sampling, and it is 4.4 GiB under the 11,264 MiB budget. `memory.events`
  shows `oom 0, oom_kill 0` before and after. What the bound leaves out is page cache and tmpfs, which the api
  barely uses.
- **WP3 A-search: closed as PASS.** Checked against the evidence: the recorded body's system prompt carries the
  chunk's known sentence, and the SSE answer is the stub's text.
- **A-abstain steps 2-3: open, lab data.** They need a fork dataset whose parse yields abstain candidates, plus an
  IMAGE2TEXT model row on the stub. They run as a follow-up cell and never with a paid model.
- **Findings:** recorded above. Each gets a fork comparison before any register entry:
  - kept log rows after a delete;
  - the agentbot run key;
  - the session GET without `reference`;
  - the "migrated" log line.

## Findings compared with the fork (2026-11-11, read-only source comparison)

Production bug register: no entry. None of the four is a defect of the production fork.
- **Kept log rows after a delete: SAME / GO-ONLY.**
  - The fork's document and dataset deletes also keep `pipeline_operation_log` rows: `document_service.py:764-803`
    and `:1215-1243`; `dataset_api_service.py:496-563`. The only trim is the per-KB cap,
    `pipeline_operation_log_service.py:326`.
  - `ingestion_task_log` is Go-only. Go's only cascade is the admin user delete, `internal/admin/user_delete.go:954-1002`.
  - Consequence: throwaway cleanup sweeps count both tables. WP3's leftover 1 + 4 rows are expected.
- **Agent delete leaves run state: SAME, plus a Go-only key.**
  - The fork's `delete_by_id` does not cascade: `common_service.py:337-345`.
  - Go's `agent:run:` hash expires after 24 h on its own: `run_tracker.go:39,107`; `server.go:624`.
  - This is the same class as WP3's "sessions survive an agent delete": parity, not a defect.
- **Session GET without `reference`: an upstream contract change, not a lab regression.**
  - The fork returns a top-level `reference` list beside `messages`: `chat_api.py:1266-1287,398-402`.
  - Go stores the reference per message and returns it only with `?include_reference=true`:
    `chat_session.go:1042-1053`; handler `:52-65`. This came with upstream's `ffef28abe` ("move reference into
    message table").
  - The lab frontend passes the flag (`web/src/hooks/use-chat-request.ts:373`). An outside client that reads
    `reference` from the plain GET gets nothing.
  - Carried to the rf-chat-go wiring work as a client parity check. Not fixed here: upstream owns the contract.
- **"Database connected and migrated successfully": GO-ONLY wording.** `internal/dao/database.go:427` prints the line
  even when `InitDB(ctx, false)`. This is cosmetic; it is fixed upstream-style when the file is next touched.

## Open

- A-abstain steps 2-3: they need a fork dataset whose parse yields abstain candidates and an IMAGE2TEXT model row on
  the chat stub. Both are lab data changes for the main agent to decide.
