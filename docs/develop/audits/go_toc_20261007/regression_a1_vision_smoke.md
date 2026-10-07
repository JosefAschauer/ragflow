# Gate V smoke after the Gate T re-vendor (P1 2d3c63ea4, invariant 170) - 2026-10-07

Verdict: **EQUAL.** A fresh stages-3 oracle recording made with the re-vendored fork (lab at dd947e1c7, nothing rebuilt) replays through the lab's real Go run path and
compares exactly equal: 6 text points, 10 vision points (`vision_global` included), 13 objects, 58 vectors. Against the OLD stages-3 oracle (b261b0749 vendor) the fork's own
output differs in no payload field name, no vector shape and no text/object content; the only differences are the document-id-derived chunk/point ids and, in 2 of 4
`vision_page` points, the order in which the page's chunks are concatenated (and the sparse vector computed from that text). The checkpoint-related fields do not appear.
Not committed. No code, vendor tree, harness or production touched; no rebuild.

Scratch root: `/tmp/claude-1000/-home-jo-rf-ragflow-go/06dd5f99-6e6d-479d-ae7f-eae824cfe474/scratchpad/smoke170/` (copies of mkcfg2.py, rt2.sh, replay2.sh, labexport2.sh, kinds.py, labsqlw.sh,
models.json; `labpy.sh` = the earlier lab driver with a private writable state dir; `oldnew.py` = the old-vs-new diff script; `ign.txt`; `compare.json`, `compare-noign.json`).

## Run identity

| Item | Value |
|---|---|
| lab dataset (label `gv-smoke170-stages3`) | `199eae841d3548c080fc1c8c3241e6c3` |
| lab document | `688c51993fb34010aa985a6ac0b47557` (same name/location/bytes as the earlier runs; source sha256 `b932e06e...27d1b`) |
| tenant | `b6d5c4fe0e4445399d07b8102c27d857` |
| ingestion_task id / generation (picked, not DB rows) | `6358cb41ba08eff3411359404e529e2e` / `7f3f049538f0e747fe23fd8148ed32af` |
| range / ledger = oracle task id | ordinal 0, (96,100] / `f3fc4e0ec6c1ccb6afcc6f23e6bc0dd6` |
| fork source | vendored P1 2d3c63ea4; repo HEAD 161615e6e (dd947e1c7 build), working tree clean apart from untracked .codegraph/.serena |

Existing gv-* datasets (`gv-jung-formula`, `gv-o2-deepdoc`, `gv-o2-docling`, `gv-o2-stages3`) and Gate D documents were not touched.

## Commands

```
labpy.sh /audit/d6_lab.py dataset gv-smoke170-stages3                       -> dataset ... 199eae84...
labpy.sh /audit/d6_lab.py upload gv-smoke170-stages3 /oracle/conquest.pdf "<name>"  -> uploaded 688c5199...
python3 mkcfg2.py $PWD 199eae84... 688c5199... Docling 97 101 3 ; labsqlw.sh < in/cfg.sql ; rt2.sh $PWD <kb> <doc>
   doc_config roundtrip True / kb_config roundtrip True
   (in/doc_config.json and in/kb_config.json are byte-identical to the old stages3/in files)
python3 vision_sidecar/harness/make_spec.py --out in/seed.json --pdf /oracle-in/source.pdf --doc-name "<name>" --location "<name>" \
   --tenant-id b6d5c4fe... --kb-id 199eae84... --doc-id 688c5199... --doc-config in/doc_config.json --kb-config in/kb_config.json \
   --from-page 96 --to-page 100 --instance-name jina-runtime --kb-embd-id jinaai/jina-embeddings-v4@jina-runtime@HuggingFace \
   --language English --parser-id general --ingestion-task-id 6358cb41... --generation 7f3f0495...
bash vision_sidecar/harness/oracle.sh in out
bash replay2.sh smoke170
bash labexport2.sh smoke170 199eae84... 688c5199... lab-final
python3 -I vision_sidecar/harness/oracle_compare.py smoke170/out/export smoke170/lab-final/export \
   --ignore-payload create_time,create_timestamp_flt --ignore-collections <4 other gv-* vision collections> --report compare.json
```
Seed differs from the old stages3 seed only in generated ids (doc, file, f2d, folder, user, user_tenant, kb, generation, ingestion task).

## Oracle

Preflight `lab ingestion tasks RUNNING: 0 (2026-10-07T17:38:45Z)`; exit 0, progress 1.0, failure null, run 33.8 s, total 81.7 s, wall 1m27s.
Peak RSS (self and children) **4060 MiB** (old: 4202). "10 units in 2 batches (size=8)". Oracle network internal=true, no published ports, Qdrant 1.19.0, teardown observed
(0 oracle containers, 0 oracle networks afterwards).
Counts: text points 6; vision points 10 = 4 `vision_page` + 4 `image` + 2 `caption`; `vision_scope_kwd` 4 page / 6 region; objects canonical 6, vision 6, source 1; structural units 0.
All as in the old stages-3 oracle.

## Replay

Preflight RUNNING 0 inside `replay2.sh`.
```
=== RUN   TestManualReplayTheOracleRange
    vision_replay_manual_test.go:188: index f3fc4e0ec6c1ccb6afcc6f23e6bc0dd6: 6 chunks, 6 vision objects allowed, 56s, err=<nil>
    vision_replay_manual_test.go:370: replayed 1 range(s): 6 chunks, 1327 tokens, 1m22s
--- PASS: TestManualReplayTheOracleRange (81.92s)
PASS
exit=0 oom=false
```
`replay_result.json`: `task_field_differences: {"tenant_llm_id": {"lab": "", "oracle": null}}` (report-only, as before).

## Compare (oracle vs lab), verbatim

Without `--ignore-collections` exit 1 solely for `collections.only_b` = the vision collections of the four other gv-* datasets (`9bed3685...` jung, `17ba796b...` o2-deepdoc,
`556143a3...` o2-docling, `a23e8bff...` o2-stages3; `lab_export.py` enumerates all tenant collections); text, objects and vision of this document ok (`compare-noign.json`).
With exactly those four ignored, exit 0:
```
{"ok": true, "text_points": 6, "vision_points": {"ragflow_b6d5c4fe0e4445399d07b8102c27d857_199eae841d3548c080fc1c8c3241e6c3_vision": 10}, "objects": 13, "vectors_checked": 58}
```
From `compare.json`: collections `config_differs []`; objects a 13 / b 13, no differences; text vectors `{"checked": 18, "kinds": {"dense": 6, "sparse": 12}, "mismatch": []}`;
vision `points_a 10, points_b 10, payload_mismatch_count 0, vectors {"checked": 40, "kinds": {"dense": 10, "multi": 20, "sparse": 10}, "mismatch": []}` (`dense` = the 10 `vision_global`).
Excluded: text `create_time`/`create_timestamp_flt` and the four cross-dataset collections only.

## New oracle export vs OLD stages-3 oracle export (what the re-vendor changed)

`oracle_compare.py` cannot be used directly: the old export is of another document (doc `bcc094c9...`, kb `a23e8bff...`), so every point id, `doc_id`, `kb_id`, `img_id`
and chunk-id field differs by construction. `smoke170/oldnew.py` maps the two ids to placeholders, drops `create_time*`, pairs points by (type, page, position, scope, text) and compares payloads and all vectors bit-exactly.

- Recorded text chunks: same 6 chunks, same `chunk_order_int` (0, 3, 10, 11, 15, 25) and content; text payload field names identical; text vectors (dense, sparse, text_lexical) bit-equal, 0 differences.
- Vision payload field names identical in both (24 fields; no new or removed field, none checkpoint-related).
- Payload differences, text (6 points): only `id`, `img_id` (both derived from doc id).
- Payload differences, vision (10 points): `id`, `img_id`, `vision_region_chunk_id_kwd`, `source_chunk_ids_kwd` (derived chunk ids), and `content_with_weight`/`content_ltks` on 2 of the 4 `vision_page` points (pages 98 and 99).
  Same chunk texts, joined in a different order: old page 98 text order is chunks 10, 11, 0 and new is 0, 10, 11; page 99 old 11, 15 and new 15, 11 (the order of `source_chunk_ids_kwd` changes with it).
- Vectors: all dense/multi (`vision_dense`, `vision_late`, `vision_global`, text dense) bit-equal for all 10 vision points; the vision `sparse` vectors differ on exactly those 2 page points (sparse is computed from the page text, whose chunk order changed); 8 of 10 vision sparse vectors equal.
- Counts: objects canonical 6 / vision 6 / source 1 in both; 10 vision points of the same kinds in both.

Reading: the points and objects are unchanged except for an ordering of chunk concatenation inside page text. The page-text chunk order follows the chunk list order and varies with the
chunk ids (which differ because the document id differs); the re-vendor also touches `rag/svr/task_executor.py` (`git diff --stat dd947e1c7~1 dd947e1c7`: 31 insertions, 8 deletions), so
this smoke did NOT isolate it: a same-ids control (re-record the old vendor with the new document's ids, or the new vendor on the old document's ids) was not made, and I did not locate the code that decides the order.
Within-vendor determinism was previously established (slice5_notes: two recordings of the same input differ only in `create_time`), and the new oracle and the lab agree exactly, so
the replay path is unaffected. Open item if the main session wants it closed: run the same-ids control.

## Not verified

The same-ids control above; any range other than stages-3 (DeepDOC, 12-page Docling, Jung); lab ingestion bookkeeping (the replay skips it by design).

## Attribution of the old-vs-new page-text order (main session)
`git show 2d3c63ea4 -- rag/svr/task_executor.py` has hunks only in `run_dataflow` (~2374),
`delete_image` (~2732), `insert_chunks` (~2742, ~2823), `do_handle_task` (~3090, ~3141, ~3191),
`task_manager` (~3523) and `main` (~3548); none in the vision-unit builder (~763-1510) that joins
`page_related_chunks`. The different join order on the page-98/99 units follows the chunk order,
whose ids derive from the document id, which differs between the two recordings. Attributed by
inspection, not by a same-ids control; the gate does not depend on it (lab equals the fork exactly
for the same recording).
