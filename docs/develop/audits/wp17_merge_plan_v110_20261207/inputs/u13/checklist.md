# U13a + U13 checklist (deploy of wp17 `ffdf1d59b` to the lab)

Lead, 2026-12-10. The gate is open: the operator chose "merge with the gaps" for U10 (amendment §11; commit
`42b6552da5`). Each row names its source. Tick a row only with an observed result and the evidence path.

Order (advisor, 2026-12-10): (A) read-only checks → (B) build only → (C) dump, stop, U12 listing → (D) dry run in a
throwaway MySQL → (E) **OP** for the real `--migrate` → (F) install, migrate, recreate, smoke, scans.

## A. Read-only preflight (before any build or write)

| # | Item | Source | Result |
|---|---|---|---|
| A1 | RC-617: `information_schema` first. Does `database_version` exist (absent/empty = unversioned)? If it exists, SELECT its row. Then the merged-model fork columns from `information_schema.COLUMNS`, starting with `knowledgebase.structure_published`. A version row plus a missing column = RC-617 B: stop before U13a | PLAN U13 row | **Done 2026-12-10.** `database_version` table absent (unversioned; the baseline runs); `structure_published` present. RC-617 stays C, not a gate. `a1.sql` |
| A2 | §6.1: no RUNNING ingestion tasks; count the running `artifact_enrichment` `task` rows (by design: enrichment + `visual_graph_due` rows with progress < 1) | PLAN §6.1; memory `feedback_deploy_preflight_task_rows` | **Done** (re-run right before C2): 0 active `ingestion_task`; open `task` rows = 3 `visual_graph_due` (idle markers), 0 `artifact_enrichment`. `a1.sql` |
| A3 | §6.2: one SELECT each for the legacy marker and `user_canvas_version.session_snapshot` | PLAN §6.2 | **Done.** `mysql_migration.database.version = v1.0.0.1`, `model_type.layout = vision128-decision512`; `session_snapshot` column absent (as at U1). `a2.sql` |
| A4 | §6.2: counts of `api_4_conversation`, drafts with `session_snapshot=true`, `agent_checkpoint_workflow` | PLAN §6.2 | **Done.** `api_4_conversation` 0 rows (columns `dsl`, `version_title` present); `user_canvas_version` 0 rows (so 0 snapshot drafts); `agent_checkpoint_workflow` table absent. Same as U1 |
| A5 | §6.2 D8 counts: datasets, chats, search apps and connectors whose creator is not the tenant owner; `api_token` with `user_id <> tenant_id`; dataset-owning tenants without a valid self membership; documents whose `created_by` differs from the dataset creator (all 0 at U1; non-zero = list rows before apply) | PLAN §6.2 | **Done, all 0:** kb 27/0, dialog 29/0, search 0, connector 0, api_token 2 (`user_id<>tenant_id` 0), owning tenants without self membership 0, documents 116 (`created_by` differs 0) |
| A6 | U4 precheck 1-4: blank-owner documents; max documents per dataset; `api_token` with NULL/blank `user_id`; documents in private datasets owned by someone else | `inputs/u4/review_callers_dispositions_r1.md`; handover 09o | **Done:** blank owner 0; max per dataset 55; token blank/NULL user 0 of 2; private foreign-owner 0 |
| A7 | U4 precheck 5: `document.id NOT REGEXP '^[A-Za-z0-9-]{1,64}$'` (0 of 116 at U4) | same | **Done:** 0 of 116 |
| A8 | U4 dataset-product check: chunks with `doc_id == kb_id` in fork-profile collections (qdrant-go by container IP, never `localhost:6333`). Any → L29 edge or fix before deploy | same | **Done:** qdrant-go 172.20.0.2; 4 fork text collections, 407,127 points, `doc_id == kb_id` 0. No L29 edge needed. `a8.py` |

## B. U13a build (no install)

| # | Item | Source | Result |
|---|---|---|---|
| B1 | wp17 worktree clean at `ffdf1d59b`; `git var GIT_AUTHOR_IDENT` = Josh66; `core.worktree` unset | handover 10c | **Done:** clean (only `.codegraph/`, `.serena/` untracked), HEAD `ffdf1d59bb86`, author Josh66, `core.worktree` unset |
| B2 | Offline build through `inputs/u3/wp17run.sh build` into `build-u2adm/bin-<topic>` | PLAN U13a; `reference_lab_go_binary_deploy` | **Done** (correction: the wrapper writes to `build-wp17/bin`, wp17 native pins): EXIT 0; sha256 `607ad24738d6…0416` (identical to the earlier `fde54cfcd` build, same code); copied to `build-wp17/bin-u13` |
| B3 | Help for each mode via `--entrypoint`; `readelf -p .comment` = LLD 20 | same; CLAUDE.md | **Done:** Ubuntu LLD 20.1.8; `--api`, `--ingestor`, `--admin`, `--migrate` help OK |
| B4 | Pre-merge (rollback) binary path and sha256 recorded | advisor | **Done:** `ragflow-go-lab/build/bin/ragflow_server` sha256 `52c0f4529fdf…26a6`, the same inside api, ingestor and admin. Copy it to `backups/` in F1 |

## C. Dump, stop, U12 listing

| # | Item | Source | Result |
|---|---|---|---|
| C1 | §6.3: dump the lab DB; record path and size | PLAN §6.3 | **Done 12:14Z** (after the A1/A2 re-run: 0 active ingestion, 3 idle `visual_graph_due`): `backups/ragflow_go-pre-u13-20261210T121432Z.sql`, 172.5 MB, sha256 `795384921c47…1b9a` |
| C2 | Stop `api`, `ingestor`, `admin` | PLAN §6.3 | **Done** (main compose `stop`, before the dump) |
| C3 | U12: list `chunks_*` points off `u7-lexical-2-fnv1a32` (id, `kb_id`, `doc_id`), qdrant-go by IP | PLAN U13 row | **Pre-read:** qdrant-go has no `chunks_*` collection, so the list is empty (as the U12 design expected). Re-check at C3 time. **Done:** still no `chunks_*` collection after the stop; list empty |

## D. Dry run

| # | Item | Source | Result |
|---|---|---|---|
| D1 | Throwaway MySQL from the dump; separate conf; print resolved host/db before running | PLAN §6.4; advisor | **Done:** dump `backups/ragflow_go-dryrun-u13-20261210T101836Z.sql` (172.5 MB, `--single-transaction`); `u13dry-mysql` on the `--internal` network `u13dry-net`; conf mysql host `u13dry-mysql`; A2-A8 counts identical on the copy |
| D2 | Check what `--migrate` and the G1-a hook reach besides MySQL; isolate it | advisor | **Done:** `conf_readers.md`: the baseline reads `conf/llm_factories.json`, `conf/system_settings.json` and the canvas templates; it returns before the provider manager. Isolated by construction: the only reachable host was `u13dry-mysql`, and the run exited 0. Conf gap → PLAN §6 amendment (wp17 conf override) |
| D3 | Merged binary `--migrate` on the copy; compare A3-A5 counts | PLAN §6.4 | **Done:** EXIT 0. Steps: layout cell A (0 rows), 6 type changes + 10 widenings, manual migrations skipped by version, schema AutoMigrate, the v1.0.0.2 normalisations (0 rows each), system settings seeded (2), canvas template seeding skipped (WARN: no template directories), versions `000000` and `000001`. After: `database_version` rows 0 and 1; legacy marker gone; layout kept; `api_4_conversation` loses `dsl`/`version_title`, gains `agent_version_id`/`runtime_state`; fork columns kept; system_settings 21→22; tables 59→61; every A4-A7 count unchanged. Second run: EXIT 0, no step |

## E. Operator

| # | Item | Source | Result |
|---|---|---|---|
| E1 | **OP:** OK for the real `--migrate`, asked with the dump path, the count comparison and the RC-617 result | PLAN §6.5 | **Operator OK 2026-12-10** (after sol r1 on the amendment) |

## F. Install, migrate, smoke

| # | Item | Source | Result |
|---|---|---|---|
| F1 | Install: `.new` + `mv -f`; sha256 inside each container after the recreate | `reference_lab_go_binary_deploy` | **Done:** old binary → `backups/ragflow_server.pre-u13-20261210T121439Z` (`52c0f452…`); installed `607ad247…`; the same inside api, ingestor, admin |
| F2 | §6.6 `--migrate` (baseline, then the G1-a lab hook) | PLAN §6.6 | **Done 12:14:49Z**, wp17 compose + override, EXIT 0, the same steps as the dry run (`deploy/migrate_real.txt`). After: `database_version` 0 and 1, legacy marker gone, layout kept, api_4_conversation columns as the dry run, fork columns kept, settings 22, tables 61 |
| F3 | §6.7 recreate `api`, `ingestor`, `admin` without `--init-superuser` | PLAN §6.7 | **Done:** wp17 compose + override; all running, RestartCount 0; args without `--init-superuser`; `/ragflow-go/conf` source `/home/jo/rf/ragflow_go-wp17/conf` in all three |
| F4 | U12 reindex: re-parse every C3 document; each DONE with chunks > 0; recount 0 off-stamp points | PLAN U13 row | **Done (vacuous):** C3 listed 0 documents; no `chunks_*` collection exists |
| F5 | Retrieval smoke, one per test dataset | PLAN §6.7 | **Done:** Psychology, music, TCM: HTTP 200, code 0, 30 chunks each (8.8 s, 1.6 s, 6.2 s) |
| F6 | Log scan `byte drift|traceback|panic` on API and ingestor (`rtk proxy docker logs`) | PLAN §6.7 | **Done (start-up window):** 0 hits in api, ingestor, admin; 0 error lines. WARNs: ingestor "embedding tokenizers unavailable" (pre-existing, in earlier deploy logs) and the ingestor's admin-unavailable line. **Correction (F7):** that line is not start order. The ingestor never reaches the admin (RC-625). `deploy/logs_*.txt`. Re-scan after the F smokes |
| F7 | Admin Service Status page shows `api` and `ingestor` (D7; gate row 6b) | PLAN §6.7, §8 | **FAIL for the ingestor, PASS for api; pre-existing, RC-625 (C).** Real admin `GET /api/v1/admin/services`, run as `admin@ragflow.io` with the bootstrap secret (the hash is over base64 of the plain password, `bootstrap.go:280-281`). It lists mysql, qdrant, minio, kvrocks, nats and `api` `ragflow-server-bb93f8a6` (alive), and no ingestor row. Cause: the ingestor is in its own netns and dials `0.0.0.0:9381`; `curl …/admin/ping` from the ingestor exits 7. The same since 2026-11-19 at least. Evidence `f7/f7_admin_services.sh` (secret read from the file, never printed), `f7/res/services.txt`, `f7/res/cause.txt`. **Blocks U13 DONE (gate row 6b) until a fix or an explicit recorded-gap ruling by the operator before U15**; wp17 stays frozen |
| F8 | Gate row 6a: `f1-c` agent-tool smoke through the deployed API | PLAN §8 | **Done 12:23Z, PASS.** `f8/f8_agent_tool_smoke.sh`: a throwaway canvas (Begin → Retrieval on TCM, a fork dataset → Message; DSL from the wp3 acceptance template) runs through `POST /agents/<id>/run` with the tcm-copy API token. Events workflow_started…workflow_finished (10), 0 error events, answer 311 chars, the empty marker absent. 4 reference chunks, all 4 among the 30 ids of a fork `/retrieval` for the same question. API window: 0 error, refus, panic, traceback or byte drift. Canvas deleted (`code 0`, 0 rows). Upstream `DeleteAgent` keeps sessions (versions and canvas only), so the one orphan `api_4_conversation` row was removed by id; the table is back to 0. `f8/res/checks.json` |
| F9 | R43: runtime proof of the Save path | PLAN §8 | **Done 12:26Z, PASS.**<br>**Fixture:** the 12-08 wiki fixture, rebuilt on the merged binary by `f9/f9_build.sh`, from the `smoke_wiki/notes.md` recipe:<br>- the stub run `u13f9wiki` uses the run-3 script, with no default reply;<br>- the canvas Compiler is pinned by `compilation_template_id`, which still takes priority in v1.1.0 (`component.go:128`);<br>- the upstream-kind dataset `f19f6946…` parsed to COMPLETED with 1 chunk, and 3 wiki pages.<br>**Save** (`f9/f9_save.sh`): `PUT /datasets/<kb>/artifacts/entity/org/kestrel-labs` returned `code 0`, and the body carries the new line. After it:<br>- new `file_commit` `67392e90…`, whose parent is the compile commit `c18ef9b5…`, with author tcm-copy, title "Kestrel Labs" and comments "u13 f9 save 1";<br>- one `file_commit_item` `modify`, storage minio, a 191-byte diff;<br>- `GET /commits?slug=entity/org/kestrel-labs` total went 1 → 2;<br>- the stub count stayed at 4, so there was no recompile;<br>- 0 "failed to record wiki page edit commit" lines in the API window.<br>So `fileCommitSvc.RecordPageEdit` runs beside the `!ee` no-op seam. The stub run ended with 4 requests, 4 hits and 0 misses.<br>**Cleanup:**<br>- dataset, canvas and group deleted (`code 0`); the group delete is soft, status 0;<br>- RC-582's orphans (4 commits, 4 items, 1 `knowledge_compile_docs` row) were left and recorded in RC-582 as the first merged-binary observation. `f9/res/` |
| F10 | U12 smoke: throwaway `?dataset_kind=upstream` dataset, one document, points carry `u7-lexical-2-fnv1a32`, one text retrieval with hits | PLAN U13 row | **Done 12:3xZ, PASS.** `f10/f10_upstream_smoke.sh`: dataset `0374cd1e…` (`?dataset_kind=upstream`, naive, jina-v4; no `fork_parser_config`); one 3-line txt document reached COMPLETED with 1 chunk. Qdrant-go (172.20.0.2) `chunks_ragflow_<tenant>_<kb>` holds 1 point, `lexical_spec_kwd` = `u7-lexical-2-fnv1a32` 1/1. Recount over every `chunks_*` collection: off-stamp 0. `/retrieval` "Which telescope does Varnholm Observatory use?": code 0, 1 chunk, the document's, which contains "Orsk". Dataset deleted (`success_count` 1); no `chunks_*` collection is left. `f10/res/` |
| F11 | Live qdrant integration run (`docker/go-lab-qdrant-it.sh`; read its target first) | PLAN U13 row; CONFORMANCE.md | **Done 12:29Z. The qdrant part passed; the wrapper exits 1 on the known native reds (RC-583).**<br>**Target read first:** the script refuses anything but qdrant-go's address on the `--internal` network `ragflow-go-lab_qdrant-go-private` (172.20.0.2, Qdrant 1.19.0). It never reaches `localhost:6333`. It writes and deletes only `chunks_ragflow_u7it<run>_*`.<br>**Run** from wp17 with the `wp17run.sh` env (build-wp17, Go 1.27.4, unit lock), `-v -count=1`:<br>- `TestChunkStoreLiveGates` PASS, `ok ragflow/internal/engine/qdrant` (the only `TestChunkStoreLive*`; `TestDocEngineQdrantLive` is outside the script's `-run` filter);<br>- `build.sh` then ran the native package with the `integration` tag: 13 absent-`testdata` FAILs and the `TestInferenceConcurrencyMixedStress` panic, which is the RC-583/RC-615 set (facet added to RC-583);<br>- 0 `u7it` collections left. `f11/qdrant_it.txt` |
| F12 | RC-619 smoke (a) re-parse with `delete` true succeeds and starts a run; (b) opposite-status toggle, no WARN "failed to resolve knowledge compile variants" for that doc; (c) delete succeeds, no row left | PLAN U13 row | |
| F13 | C47: `vision_sidecar/test_canonical_answer.py:395` `LAB_GAPS["api_4_conversation"]` gains `dsl`, `version_title` (bind-mount preflight first: no RUNNING ingestion) | PLAN §4 C47, §6.7 | |
| F14 | L68: `node docs/develop/audits/rc192_web_jest_20261118/pipeline_replay.mjs <repo> <web/node_modules>` → `XSS_SURVIVORS=0 CODE_TEXT_LOST=0` on the deploy tree | rebase prompt L68; `worklist_u14.md` | |
| F15 | R32: full web jest on the deploy tree; red set equals `inputs/u3/web_known_red_tag_v110.txt` | `worklist_u14.md`; `inputs/u3/report_layer7_r1.md` | |
| F16 | Update memory `feedback_rc3_server_start_does_not_migrate.md` (L30) | handover 10c | |
| F17 | Browser: the VLM picker list fills on the chat settings page (the pre-merge chat detail had no `user_id`, so the models request never fired) | `handover_20261208y_lab_next.md:27-29` (deferred to the U13 post-deploy smoke, part of U3's DONE); added 2026-12-10 | |
| F18 | Browser: the datasets list total shows (pre-merge the binary sent `total_datasets` and the web read `total`) | same | |
| F19 | PDF smoke on the merged binary covering the merged `deepdoc/native` code (`dla.go` session cache, `ModelInput`): one PDF, upstream kind (DeepDOC path), parse COMPLETED with chunks > 0 | wp17 `go_lab_rebase_prompt.md:5221` (L108 E-f: "covered by U13's post-deploy PDF smoke"); added 2026-12-10 | |

Rollback (§6.8 + amendment): `DROP DATABASE`, `CREATE DATABASE`, load the dump, re-run A1, then the pre-merge binary on the main compose file; never run the old binary on the migrated DB.

Review of the amendment: `../../review_u13conf_sol_r1.md`, sol r1 APPROVE WITH CHANGES; F1 (compose calls only through wp17 + override until U15), F2 (rollback drops the DB) and F3 (this table) applied. No round 2.
