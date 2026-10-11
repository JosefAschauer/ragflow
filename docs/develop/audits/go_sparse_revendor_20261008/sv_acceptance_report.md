# Gate SV acceptance and SV-e (lab), 2026-10-11

Plan: `gate_sv_plan_v2.md` ("Oracles", "Acceptance", SV-e) + `gate_sv_plan_v2_1.md` (N4–N8, item 6, item 10);
`sv_a_report.md`, `sv_cd_report.md` ("Acceptance commands"). Code under test: HEAD `2cad71dc1` (= `2b805864a` plus
docs); lab api/ingestor/admin at 2b805 (deployed 17:15 UTC), sidecar live through the read-only `vision_sidecar/`
mount. Nothing committed. Production read only (SELECTs, Qdrant scrolls, every probe under `timeout`).

## Outcome

| Step | Result |
|---|---|
| 1 Gate T acceptance 2 under the triple, runs (a)/(b)/(c) | **EQUAL ×3** (45/46/16 text points incl. 1/2/1 TOC, `sparse` non-empty and exact on every point; strict stub 0 misses) |
| 2 Vector oracle: O1 English + TOC / Riemann German / O2 Docling 3 ranges | **EQUAL** 45/45, 20/20, 58/58 for `sparse` and for `text_lexical`; German under English differs 20/20 (control); unmodified `--verify` refuses on pending stamps (F-Q-18) |
| 3 Production comparison: Feinberg PDF (music, English, parsed 2026-10-11) | **EQUAL** 7/7 paired, `sparse` 7/7, `text_lexical` 7/7 |
| 4 Query acceptance 4 | **PASS**: 40 sparse-leg candidates on the re-ingested dataset, 0 on the pre-SV one; API top-1 = sparse-leg rank 1 |
| SV-e | imported datasets carry production's vectors (non-empty on every text point); 24 lab-ingested datasets have empty sparse on all 615 points, used by no later gate: **re-parse none** |
| Cleanup | 7 throwaway datasets deleted; nothing left but the known `ingestion_task`/run-log survivors |

No defect found.

Evidence: `sv_acceptance_evidence/` (one directory per step/run). Harness added (uncommitted):
`vision_sidecar/harness/sv_vector_oracle.py` (fetch / encode / forkverify / pair / emptyscan / encode-query / sparseleg) and
`vision_sidecar/harness/sv_lab_api.py` (throwaway datasets through the public API as ingest-check). Scratch drivers
(not in the repo): Gate T's `tc/` scripts copied and patched (session scratchpad `sv/acc/tc/`, list under Step 1).

Preparation:
- Backup before step 1: `/mnt/backup/ragflow-go-lab/db-backups/ragflow_go-pre-svacc-20261011T1748.sql`
  (`mysqldump --single-transaction`, "Dump completed"). Preflight: no lab `ingestion_task` RUNNING.
- `forkrun-record.test` rebuilt from the 2b805 tree (the 2026-10-08 binary predates SV-c and sends no `settings`;
  its old `/mnt/backup/...` path is gone): `build.sh --test-manual -c -o bin/forkrun-record-2b805.test
  ./internal/ingestion/forkrun/` in the pinned builder; `.comment` = clang 20.1.8 / LLD 20.1.8;
  `-test.list Manual` in the app image lists the three manual tests. The deployed server binary is untouched.

## Step 1 — Gate T acceptance 2 under the triple

Method: Gate T's (`go_toc_20261007/acceptance_t_oracle.md`), per run: dataset through the Go API + O1 upload, fork
config by SQL (`mkcfg_toc.py`, production O1 config), record-mode oracle (harvest), fixtures rendered to scratch and
proved against the harvest **and** against the committed fixtures, strict oracle (own MySQL/Redis/Qdrant/MinIO, torn
down after the run; `oracle_common` now records with the triple), Kvrocks `forkllm:*` flush, lab replay through
`Runner.Run` (`TestManualReplayTheOracleRange`, binary at 2b805), lab export, `oracle_compare.py` (exact; payloads
except `create_time`/`create_timestamp_flt`; every vector float32-exact; `sparse` exact by default). The stub serves
the **committed** fixtures (`toc_fixtures/*.fixtures.json`, nothing re-rendered into the repo). Added check
(`sparsecheck.py` over both exports): per side, how many text points carry a non-empty `sparse`, and the TOC point's
sparse size. Gate T's own runs had an empty `sparse` on both sides (the lab stored empty vectors before SV-c), so
`vectors_checked` stays 3 per point (dense, sparse, text_lexical); the sparse check shows what changed.

Deviations from Gate T's scripts: `d6_lab.py` create body `parser_id` → `chunk_method` (the F-e validator refuses
`parser_id`; scratch copy `d6_lab_sv.py`); `setup_name.sh` (no `parser_id='naive'` SQL edit, retired by T-c-2);
fixtures rendered to scratch, not into `toc_fixtures/`.

| Run | Dataset (lab, throwaway) / doc | Config | Ranges | Stub oracle / lab (strict, committed fixtures) | Multiset sha256 (both) | Render proof | Compare | Text sparse non-empty (oracle / lab) | TOC sparse nnz (both) |
|---|---|---|---|---|---|---|---|---|---|
| (a) | gv-toc-sv-a `7a5c095a…` / `38ec6e9d…` | production O1, Docling, TOC, pages [[1,1024]] | (0,38] | 31/31 hits, 0 misses / 31/31, 0 | `3e86c285…` (= Gate T (a)) | 31 rendered ⊂ 32 committed, 0 answer differs | **EQUAL**: 45/45 points, 0 payload mismatch, 135 vectors checked, 0 mismatch, objects 46/46 | 45/45 / 45/45 | 1 TOC, 155 |
| (b) | gv-toc-sv-b `849c428e…` / `e178947e…` | same, pages [[1,20],[20,39]] | (0,19], (19,38] | 32/32, 0 / 32/32, 0 | `40fdf9f6…` (= Gate T (b)) | 32 = 32, 0 differ | **EQUAL**: 46/46, 0, 138, 0, objects 46/46 | 46/46 / 46/46 | 2 TOC, 133 and 45 |
| (c) | gv-toc-sv-c `9a9a34e5…` / `1fe8e580…` | TOC + vision (O2 vision settings, SPLADE), pages [[1,13]] | (0,12] | 11/11, 0 / 11/11, 0 | `ccc2edc5…` (= Gate T (c)) | 11 = 11, 0 differ | **EQUAL**: 16/16, 0, 48, 0, objects 33/33; vision 21 points | 16/16 / 16/16 (+21 SPLADE vision sparse, equal) | 1 TOC, 91 |

Every replay: `cache_errors=0`, PASS, exit 0 (`replay-lab-*.log`); Kvrocks `forkllm:*` flushed before each replay
(`cache-flush-*.json`); oracle stacks torn down after each run (0 `ragflow-go-oracle` containers or volumes after the last run, `cleanup/oracle-stack-after.txt`). Point
ids are equal on both sides, so the compare pairs every text point, the TOC point(s) included, and the `sparse`
vector of each was compared exactly (oracle_compare's default; a missing vector on one side is a mismatch).
Compared with Gate T's runs (empty `sparse` on both sides), the only change is that both sides now carry the
non-empty text sparse vector, including the TOC point's re-encoded one. Verdict: **EQUAL ×3**.

Evidence: `sv_acceptance_evidence/step1-run-{a,b,c}/` (compare.json/line, transcripts and summaries, render proofs,
replay logs, oracle seed and seed evidence, `sparsecheck.json`, `ids`; the record-mode harvests stay in the
session scratchpad).

## Step 2 — vector oracle (N4, N6, N7, N8)

Method: three throwaway datasets created and parsed through the public API as ingest-check (no SQL;
`sv_lab_api.py create/upload/parse-wait`, strictly one parse at a time, preflight: no active lab ingestion task and
no oracle stack). Each document's points read back from lab Qdrant with payloads and the `sparse` and
`text_lexical` vectors (`sv_vector_oracle.py fetch`), then re-encoded in the lab runtime under index mode's own
isolation and module load, after `rag_tokenizer.tokenizer.set_language(<dataset language>)` (the SV-a adapter's
call): `TokenSparseEmbeddingModel(2**32).encode_queries(sparse_source_text(payload))` and
`build_text_lexical_vector(payload)` (`encode`). Equality: identical index lists and values equal after a float32
cast (Qdrant stores float32), and separately within `--verify`'s tolerance (rel 1e-6, abs 1e-7). `title_tks` is
taken from the payload as stored (`build_text_lexical_vector` re-tokenises that stored string under the language set),
so the German claim excludes how `title_tks` itself was produced (N8). The oracle is exact against the vendored encoder under the adapter's language; it is not a production
comparison (N4).

| Document | Dataset (language) / doc | Config | Parse | Points (TOC) | `sparse` exact | `text_lexical` exact |
|---|---|---|---|---|---|---|
| O1 *Dividing the Sky*, English, TOC on (N7) | sv-o1-7b7ef4b8 `fd0226ec…` (English) / `de4b8373…` | production O1 config (Gate T run (a)'s, vision keys dropped), Docling, pages [[1,1024]], task_page_size 121 | COMPLETED 145 s, 45 chunks / 13617 tokens; strict stub `o1-whole` 31/31 hits, 0 misses, multiset `3e86c285…` | 45 (1) | **45/45** (TOC: 155 terms) | **45/45** |
| Riemann *Grundformen der Angst*, German (N6) | sv-german-94630041 `3ffcbc28…` (**German**, row and GET) / `3961a07f…` | the imported document's config (Docling), LLM stages and vision off, pages [[1,20]] | COMPLETED 210 s, 20 chunks / 4913 tokens | 20 (0) | **20/20** | **20/20** |
| O2 *The Conquest of Civilization*, Docling multi-page | sv-o2-b48bdd19 `ed33622a…` (English) / `4090290c…` | the D6 O2 Docling config (pages [[97,133]]), LLM stages off | COMPLETED 255 s, 3 ranges (96-108, 108-120, 120-132), 58 chunks / 11850 tokens | 58 (0) | **58/58** | **58/58** |

Negative control (the oracle discriminates the language): the German document's 20 points re-encoded under English
differ on **20/20** `sparse` and **20/20** `text_lexical` (`negative-control-german-points-encoded-english.json`);
the tokenizer probe "Kinder Ergebnisse" reads `kind ergebnis` under German and `kinder ergebniss` under English.
The German content is ordinary German prose (e.g. "Die erste Forderung, in unserem Gleichnis der Rotation
entsprechend …").

**Unmodified `--verify` (English document only).** The vendored `TextSparseSpaceMigrator.verify()` (the class
`migrate_text_sparse_space.py --verify` runs), unmodified, scoped to the O1 document (`forkverify`):
`counts = {"total": 45, "pending": 45}`, then `RuntimeError: …: 45 points remain pending`. It refuses before
comparing anything: `verify` requires every point in scope to carry the migration stamp
`sparse_space_int == 2**32`, and ordinary ingestion never stamps it (the module docstring says so; production's own
2026-10-11 Feinberg points carry no `sparse_space_int` either). The script itself cannot be run on the lab as-is:
its scope is the whole tenant collection through SQL (`successful_document_ids` reads `document.run`, which the Go
schema does not have), and making `verify` pass would need `--apply`, a tenant-wide rewrite. Recorded as fork-defect
candidate **F-Q-18** (below); the harness comparison above is the oracle (it is `--verify`'s own comparison, plus
`text_lexical` and the language).

Evidence: `sv_acceptance_evidence/step2-{o1,german,o2}/` (`vector-oracle-*.json` per point, `forkverify-o1.json`,
live logs, stub transcript and summary for O1).

## Step 3 — production comparison (N5, item 6)

Document: **"Der unergründliche Feinberg (von Ekaterina Klyuchnikova).pdf"**, production `2da6d50f6f558afdc8d579ed4f43da8e`
in dataset **music** (`fb3d6b9e…`, language **English**), 142,301 bytes, 4 pages, 7 chunks.
- Premise (production read only): parsed 2026-10-11 04:06:37 (`process_begin_at`; tasks: range 0-4 and an
  `artifact_enrichment` task, both progress 1). The production executor processes started 2026-10-08 17:09 UTC
  (after the 08:32 restart), cwd `/ragflow-src`; production HEAD `a2d347baf` has `d0cfeec38` as ancestor;
  `/ragflow-src/rag/utils/sparse_vector.py` defines `sparse_source_text`; the container's `service_conf.yaml` carries
  the triple (token / 4294967296 / multilingual); `MAX_CONCURRENT_TASKS=2` (executor start, its environment and the ancestry: `production-premise.txt`). `text_lexical.py`, `rag_tokenizer.py`,
  `string_utils.py` and `embedding_utils.py` are byte-identical to the vendored ones. `sparse_vector.py` differs only
  by inv-172 (`heading_prefix_kwd` prepended to the sparse input, not vendored); none of the 7 points carries
  `heading_prefix_kwd`, so the input is the same.
- No `question_kwd`, no `artifact_label`, no TOC on any of the 7 points (item 6): all 7 are ordinary text rows.
- Production side = the lab's imported points (tenant `18ae692a…`): a read-only scroll of production Qdrant
  (`qdrant`, `ragflow_18ae692a…`) gave the same 7 points with identical payloads, `sparse` and `text_lexical` (`pair` of that scroll against the
  lab parse: `pair-feinberg-production-scroll.json`, 7/7 and 7/7; none carries `sparse_space_int`).
  The production points also equal the vendored encoder under English (7/7 and 7/7).
- Lab side: a copy of the file (from lab MinIO, sha256 `60810462…`) in throwaway sv-feinberg-e0a4d512 (`7de9979a…`,
  English), uploaded under the exact name (so `docnm_kwd` is equal), doc `65317139…`, with the document's own
  config (DeepDOC, vision on with the lab's `jina-runtime` model ref instead of production's VLLM ref,
  `vision_adaptive_scope` false explicitly; artifact enrichment, RAPTOR and GraphRAG off because the lab refuses
  those stages at plan time; `throwaway-parser-config.json`). COMPLETED in 130 s, 7 chunks / 1081 tokens.
- Pairing by (`content_with_weight`, `position_int`) and ordinal within equal keys (`pair`): **7 paired, 0 unpaired**
  on either side. Every other payload field of every pair is equal too (only `id`, `doc_id`, `kb_id`, `img_id`,
  `create_time`, `create_timestamp_flt` differ, by construction; no `chunk_order_int` on either side).
- Result: `sparse` **EQUAL 7/7**, `text_lexical` **EQUAL 7/7** (indices identical, values identical as float32).
  Exact claim: English dataset, production's language state known (N5). German cannot be checked against
  production (all production datasets are English).
- Vision: no vision point for this document on either side (production's music vision collection and the
  imported copy hold 0 points of `2da6d50f…`; the throwaway's vision collection was never created).
- Deviation, recorded: artifact enrichment ran in production (its task row) and is off in the lab; it wrote no field
  to these 7 points (no `artifact_label`, no `heading_prefix_kwd`), so the compared inputs are the same.

Evidence: `sv_acceptance_evidence/step3-feinberg/`.

## Step 4 — query acceptance 4 (hybrid queries return sparse-leg candidates)

Method (the API route, the harness's alternative the brief admits): the live API's fork retrieval route (query
workers at 2b805, start frame with the triple from `fork_sidecar.qdrant_text_sparse`) on sv-o1 (O1, parsed after
SV-c, step 2) and on **gv-toc-name-a** (`f5d64f18…`, the same O1 file and the same production O1 config, parsed
2026-10-08 before SV-c: empty sparse vectors), one question each: "Regiomontanus and Campanus house division".
Beside it, the hybrid query's sparse prefetch replayed alone against lab Qdrant with a filter reconstructed
from the fork's `qdrant_conn._build_filter` (S2 shape, written by hand, not taken from the worker: kb_id, available_int, the group/navigation IsEmpty exclusions; limit 1024):
the query vector is the fork's `encode_sparse_queries(question)` = `TokenSparseEmbeddingModel(2**32).encode_queries`
at query time's English (`encode-query`: tokens `regiomontanus and campanus hous divis`, 5 terms). The worker's own
Qdrant request bodies are not observable on the live lab (the Go query gateway relays bytes without logging them);
the replay reproduces the sparse leg's request shape, and the API answer is checked against it.

| Dataset | Sparse-leg candidates | API retrieval (code 0, total 43, 30 chunks) | API chunks that are sparse-leg candidates | API top-5 → sparse-leg rank |
|---|---|---|---|---|
| sv-o1 (after SV-c) | **40** | top-1 `a6de44d8…` "The associated mundane position …", similarity 0.667 | **30/30** | 1, 6, 4, 2, 3 |
| gv-toc-sv-a (step 1 (a) replay, after SV-c) | 40 | — | — | — |
| gv-toc-name-a (before SV-c) | **0** | top-1 "The solid dots on it mark …", similarity 0.5; the sparse-leg rank-1 chunk's text is 5th | 0 | none |

Same document, same chunks. The PASS rests on two observations: the sparse leg returns 40 candidates on the
re-ingested dataset and 0 on the pre-SV one, and the re-ingested dataset's API top-1 is the sparse leg's rank 1
(5th on the pre-SV dataset, which ranks on the dense leg alone). "30/30 API chunks are candidates" adds little,
since 40 of the 45 points are candidates. **PASS.** Evidence:
`sv_acceptance_evidence/step4-query/`.

## SV-e — lab data with empty text sparse vectors

Inventory (`sv_vector_oracle.py emptyscan`, a scroll with vectors: Qdrant's `has_vector` counts an empty sparse
vector as present, and the pre-SV lab stored **empty** vectors, not absent ones):

- **Imported datasets (tenant `18ae692a…`), the data Q1-e compares:** music 3,311 / 3,311 text points with a non-empty
  `sparse` and `text_lexical`; Psychology 16,119 / 16,119; TCM 41,750 non-empty + 314,126 empty — the empty ones are
  TCM's visual-graph rows (`visual_graph_kwd`, no `doc_id`), which carry an empty `sparse` in production too (read-only
  scroll of production with vectors, `sv-e/tcm-visual-graph-sparse.jsonl`: 314,126 `visual_graph_kwd` rows on both
  sides, 0 with a non-empty `sparse` on either; production holds 4 more `doc_id`-less rows without
  `visual_graph_kwd`, added after the import). They carry production's vectors; **no re-parse**.
- **Lab-ingested datasets (tenant `b6d5c4fe…`, 24 created 2026-10-05 … 10-08, before SV-c):** every point has an empty
  `sparse` (0 non-empty of 615 points in total; `text_lexical` non-empty on all 615), including the TOC points of
  gv-toc-a/b/c/e and gv-toc-name-a/b. Per dataset: `sve-lab-tenant.json`; names: `lab-tenant-datasets.tsv`.

Which later gates use them: none takes their points as input. Q1-e uses the imported data (above). F-h used
gv-toc-c only to download O1 (`f_h_acceptance.py create`), not its points. The D6 open item (fork fix F-D6-2, "then
re-record O1 and O2 DeepDOC") re-parses by construction. The ledger names gv-toc-* and gv-o2-*/gv-jung-formula only
as holders of past acceptance runs.

Decision: **re-parse none** (no lab MySQL backup beyond the step-1 one was needed: no existing dataset was re-parsed).
Recommendation for the 24: keep them as the record of their gates' runs, marked pre-SV (retrieval over them runs on
the dense leg alone, as step 4 shows for gv-toc-name-a); re-parse one in the lab only when a later gate takes it as
input (backup first), or delete them in one cleanup with the operator's go. Three hold no point at all (s8, s4, gv-toc-d).

## Cleanup

All seven throwaway datasets deleted through `DELETE /datasets` as ingest-check (code 0, `success_count` 1 each):
sv-feinberg `7de9979a…`, sv-german `3ffcbc28…`, sv-o1 `fd0226ec…`, sv-o2 `ed33622a…`, gv-toc-sv-a `7a5c095a…`,
gv-toc-sv-b `849c428e…`, gv-toc-sv-c `9a9a34e5…`. After (`cleanup/cleanup-after.txt`, before in
`cleanup-before.txt`): per dataset 0 rows in `knowledgebase`, `fork_dataset_profile`, `document`,
`fork_document_config`, `fork_object_inventory`, `task`, `file2document`; 0 text points by `kb_id`; no vision
collection (gv-toc-sv-c's, 21 points, is gone); 0 MinIO entries under the dataset prefix. Survivors, as F-h found:
the four API-parsed datasets' `ingestion_task` row (1 each) and its run-log rows (26 in all; upstream Go tables, not a
fork parity gap); the Gate T replays write no `ingestion_task`. Lab dataset count back to 27; no `file` row of ingest-check created since 17:33 UTC under the four uploaded
names. No oracle container or volume left. The imported datasets were only read.

## Findings

- **No defect found** in SV-a, SV-c or SV-d: every comparison is EQUAL.
- **F-Q-18 (fork-defect candidate, recorded; production not changed):** `migrate_text_sparse_space.py --verify`
  cannot verify freshly ingested points. `TextSparseSpaceMigrator.verify` refuses while any point in scope lacks the
  migration stamp `sparse_space_int`, and inv-171 ingestion never stamps it, so after the migration every newly
  parsed document makes `--verify` fail ("N points remain pending") although its vectors are correct (the lab's 45
  O1 points: pending 45, yet equal to the encoder 45/45). The script also scopes by `document.run` (fork schema).
  Not a lab issue; the vector oracle replaces it here.
- Note: production's `sparse_vector.py` carries inv-172 (heading-prefix sparse input), which is not vendored; it only
  affects points with `heading_prefix_kwd` (artifact enrichment, refused in the lab).
- Lab note: Qdrant's `has_vector` counts an empty sparse vector as present; the pre-SV lab points carry empty ones
  (SV-e scan reads the vectors).

## Deviations

1. `forkrun-record.test` rebuilt at 2b805 to a new name (`forkrun-record-2b805.test`); the old binary is kept.
2. Gate T scripts: `d6_lab.py` create body `chunk_method` (validator), `setup_name.sh`, fixtures rendered to scratch;
   the stub served the committed fixtures, which the renders reproduce (31 ⊂ 32, 32 = 32, 11 = 11, 0 answer differs).
3. Step 2 ran the vector oracle on API parses (no SQL); the German document is bounded to pages [[1,20]] (20 chunks),
   vision off; O1 and O2 configs are Gate T's / D6's with the vision keys dropped (vision off).
4. The unmodified `--verify` was run as the vendored class on the O1 document only (the script's own scope is the
   tenant collection through fork SQL); it refuses (F-Q-18).
5. Step 3's lab parse drops the LLM stages the lab refuses (artifact enrichment, RAPTOR, GraphRAG) and uses the lab's
   vision model reference; no compared field depends on them (shown above).
6. Step 4 used the API route plus a replay of the sparse prefetch; the worker's own request bodies were not captured.
7. One API poll died with 401 when a second login replaced the session token (`sv_lab_api.py wait` added; poll
   resumed; the parse itself was unaffected).

## Review fixes (codex-code-reviewer, `scratchpad/sv/review_sv_acc.md`: SHIP WITH FIXES, no verdict changed)

- `sv_vector_oracle.py`: `encode`'s verdict is float32-exact on every point (`close` is information only) and needs
  at least one point; `pair`'s needs at least one pair and both vectors present on every pair; equal-key groups
  are compared as multisets (point ids differ between the sides by construction). The recorded evidence passes the
  new verdicts (`encode` recomputed from every `vector-oracle-*.json`'s totals; `pair` re-run on Feinberg); empty
  inputs now fail.
- Evidence added: `step3-feinberg/production-premise.txt`, `pair-feinberg-production-scroll.json`,
  `sv-e/tcm-visual-graph-sparse.jsonl`, `cleanup/oracle-stack-after.txt` (all read-only; production probes under
  `timeout`).
- Scratch `prod_ro.sh`: the password travels on stdin into the container (no host command line), one statement only,
  read-only transaction.

## Checks after the harness was added

The two harness files live in `vision_sidecar/harness/`, beside the sidecar modules' static scans: lab image
`unittest test_canonical_index_language.SetterTests test_vendor` → `Ran 24 tests` / `OK` (the setter scan globs only
the sidecar's top level; the vendor manifest is unchanged).

## Scratch helpers (session scratchpad `sv/acc/`, not in the repo)

`tc/` (Gate T's scripts copied: `acceptsv.sh`, `setup_name.sh`, `mkseed.sh`, `replay_toc.sh`, `labexp.sh`, `cmp.sh`,
`cache.sh`, `lab6.sh`, `lpy.sh`, `render.sh`, `rmr.sh`, `save.sh`, `sparsecheck.py`, `textsparse.py`,
`d6_lab_sv.py`), `api.sh`, `orc.sh`, `enc.sh`, `live_api.sh`, `cleancheck.sh`, `backup.sh`, `labsql.sh`,
`prod_ro.sh` (SELECT-only, bounded), `getobj.py` (lab MinIO read), `builder-manual-2b805.sh`.
