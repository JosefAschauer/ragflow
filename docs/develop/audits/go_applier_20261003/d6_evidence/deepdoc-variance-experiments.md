# DeepDOC variance experiments (2026-10-06, O1 Dividing the Sky, 38 pages, task_page_size 64)
Each recording pair is one TestManualRecordTheIndexedRun (two sidecar runs on identical input). No document text.
## 1. PYTHONHASHSEED=0, random unseeded
```
=== RUN   TestManualRecordTheIndexedRun
--- PASS: TestManualRecordTheIndexedRun (417.33s)
PASS
$SCRATCH/d6-live/record-o1-deepdoc-seed0/record-1.json $SCRATCH/d6-live/record-o1-deepdoc-seed0/record-2.json differ: byte 1230, line 33
```
## 2. random.seed(0) in isolate() (temporary edit), one pair
```
PASS
$SCRATCH/d6-live/record-o1-deepdoc-rseed/record-1.json $SCRATCH/d6-live/record-o1-deepdoc-rseed/record-2.json differ: byte 1229, line 33
recordings: 49 and 49 chunks; same ids True; non-volatile fields that differ []; objects 49 and 49, equal True
chunk ids: recorded 49, lab points 49, equal False
recorded fields absent or unequal in the lab over 31 common chunks: {'source_blocks_json': 3}
0
```
## 3. Seed committed (05e6f6022): live re-ingest of O1 and O2 DeepDOC, then one pair each
```
16:30:40 rerun-with-delete o1-deepdoc 2581c5bbb7f84c6491fb883db4aac71f
rerun-delete 200 0 success
16:35:05 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
1	1	49	10094	252.6
-- knowledge base counters vs sums (doc_num chunk_num token_num | docs chunks tokens)
1	49	10094	1	49	10094
-- ingestion task
COMPLETED
-- ledger (from_page to_page progress)
0	38	1
-- inventory rows / document config rows
-- task log (event phase message)
1	0	Task is queued...
1	0	Task is running...
0	1	Page(1~38): 49 chunks
0	1	Page(1~38): indexed 49 chunks
2	0	Task completed.
-- qdrant text points / metadata point / metadata keys
49
--- PASS: TestManualRecordTheIndexedRun (398.23s)
PASS
$SCRATCH/d6-live/record-o1-deepdoc/record-1.json $SCRATCH/d6-live/record-o1-deepdoc/record-2.json differ: byte 1229, line 33
recordings: 49 and 49 chunks; same ids False; non-volatile fields that differ ['source_blocks_json']; objects 49 and 49, equal False
chunk ids: recorded 49, lab points 49, equal True
recorded fields absent or unequal in the lab over 49 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 49, 'text_lexical_generation_kwd': 49}
objects: recorded 49, stored 49, keys equal True, bytes equal True
bucket listing: listed 50 object(s); unaccounted 0
inventory rows outside the dataset bucket: 0
determinism:
  stable chunks (identical minus volatile in both recordings): 38 of 49 and 49
  stable chunks in the lab with all fields equal: 38 of 38
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 11; matching a variant of either recording exactly: 11
  stable objects (same key, size, sha in both recordings): 48 of 49 and 49; of those stored identically: 48
UNRESOLVED (recordings differ: determinism limit not separable)
in scope: production 29, lab 25
matched keys 18; production only [(3, 0), (8, 0), (11, 1), (13, 1), (15, 0), (20, 0), (23, 0), (25, 0), (32, 0), (36, 0), (37, 1)]; lab only [(4, 0), (9, 0), (14, 0), (22, 0), (24, 0), (34, 0), (38, 0)]
fields equal over matched keys: {"content_with_weight": 0, "content_ltks": 0, "content_sm_ltks": 0, "title_tks": 18, "title_sm_tks": 18, "page_num_int": 1, "position_int": 0, "top_int": 0, "available_int": 0, "source_blocks_json": 0, "img_id": 18}
whole-scope text similarity 0.8674; identical False; sha prod 892eb31627 lab 31b3758977
16:43:21 rerun-with-delete o2-deepdoc 364b4e53e67e40b19f10677e45c6f91f
rerun-delete 200 0 success
16:50:46 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
1	1	39	11853	436.6
-- knowledge base counters vs sums (doc_num chunk_num token_num | docs chunks tokens)
1	39	11853	1	39	11853
-- ingestion task
COMPLETED
-- ledger (from_page to_page progress)
96	108	1
108	120	1
120	132	1
-- inventory rows / document config rows
-- task log (event phase message)
1	0	Task is queued...
1	0	Task is running...
0	1	Page(97~108): 15 chunks
0	1	Page(97~108): indexed 15 chunks
0	1	Page(109~120): 11 chunks
0	1	Page(109~120): indexed 11 chunks
0	1	Page(121~132): 13 chunks
0	1	Page(121~132): indexed 13 chunks
2	0	Task completed.
-- qdrant text points / metadata point / metadata keys
39
--- PASS: TestManualRecordTheIndexedRun (630.90s)
PASS
$SCRATCH/d6-live/record-o2-deepdoc/record-1.json $SCRATCH/d6-live/record-o2-deepdoc/record-2.json differ: byte 2316, line 42
recordings: 39 and 39 chunks; same ids False; non-volatile fields that differ ['source_blocks_json']; objects 39 and 39, equal False
chunk ids: recorded 39, lab points 39, equal False
recorded fields absent or unequal in the lab over 38 common chunks: {'source_blocks_json': 1}
applier additions (lab-only fields) by name and chunk count: {'available_int': 38, 'text_lexical_generation_kwd': 38}
objects: recorded 39, stored 39, keys equal False, bytes equal False
bucket listing: listed 40 object(s); unaccounted 0
inventory rows outside the dataset bucket: 0
determinism:
  stable chunks (identical minus volatile in both recordings): 35 of 39 and 39
  stable chunks in the lab with all fields equal: 35 of 35
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 4; matching a variant of either recording exactly: 4
  stable objects (same key, size, sha in both recordings): 36 of 39 and 39; of those stored identically: 36
UNRESOLVED (recordings differ: determinism limit not separable)
in scope: production 26, lab 25
matched keys 21; production only [(114, 0), (115, 0), (117, 0), (120, 0), (125, 0)]; lab only [(113, 0), (116, 0), (119, 0), (124, 0)]
fields equal over matched keys: {"content_with_weight": 0, "content_ltks": 0, "content_sm_ltks": 0, "title_tks": 0, "title_sm_tks": 0, "page_num_int": 1, "position_int": 0, "top_int": 0, "available_int": 21, "source_blocks_json": 0, "img_id": 21}
whole-scope text similarity 0.9632; identical False; sha prod 03ca69d9b4 lab a9de05f6f1
```
## 4. Seeded and single-threaded (OMP/OpenBLAS/MKL/ONNX intra- and inter-op = 1, temporary edit), two pairs = recordings 0–3
```
PASS
$SCRATCH/d6-live/record-o1-deepdoc-t1a/record-1.json $SCRATCH/d6-live/record-o1-deepdoc-t1a/record-2.json differ: byte 1229, line 33
PASS
$SCRATCH/d6-live/record-o1-deepdoc-t1b/record-1.json $SCRATCH/d6-live/record-o1-deepdoc-t1b/record-2.json differ: byte 1230, line 33
0 1 differ: ids common 31 of 49
0 2 identical
0 3 differ: ids common 48 of 49
1 2 differ: ids common 31 of 49
1 3 differ: ids common 31 of 49
2 3 differ: ids common 48 of 49

```

## 5. Seeded O1 pair from section 3: recording 1 chunks that differ from recording 2
Each recording-1 chunk outside the stable set against the closest recording-2 chunk (`ws` = whitespace-only edit).
```
1cddbc55 pages [22, 23, 24] content edits [('insert', 'ws')] fields ['content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 9 vs 10
22ee3e0a pages [29, 30] content edits [] fields ['source_blocks_json'] source blocks 8 vs 8
2a371f58 pages [28, 29] content edits [] fields ['source_blocks_json'] source blocks 8 vs 8
2a5553f6 pages [35, 36] content edits [] fields ['source_blocks_json'] source blocks 11 vs 11
451a5e1f pages [37] content edits [] fields ['source_blocks_json'] source blocks 3 vs 3
705d3249 pages [33, 34] content edits [] fields ['source_blocks_json'] source blocks 11 vs 11
a2460b92 pages [24, 25, 26, 27] content edits [] fields ['source_blocks_json'] source blocks 12 vs 12
aab0debb pages [38] content edits [] fields ['source_blocks_json'] source blocks 1 vs 1
bfcb78bd pages [34, 35] content edits [] fields ['source_blocks_json'] source blocks 7 vs 7
de4662b6 pages [31, 32, 33] content edits [] fields ['source_blocks_json'] source blocks 13 vs 13
e05fde0f pages [30, 31] content edits [] fields ['source_blocks_json'] source blocks 7 vs 7
```

## Edit used in section 4 (temporary, reverted; in isolate()'s environment, which ocr.py reads after isolate())
```diff
-                      OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2",
+                      OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OCR_INTRA_OP_NUM_THREADS="1", OCR_INTER_OP_NUM_THREADS="1",
```
Section 2 used `random.seed(0)` inserted after the `oom_score_adj` write in `isolate()`, the place 05e6f6022 committed it.

## 6. Seeded, single-threaded pair a (section 4, recordings 0 and 1, 31 of 49 ids shared)
Recording-0 chunks outside the stable set against the closest recording-1 chunk. Edits begin in one chunk on pages 7–9 (whitespace); every later difference is text moving across chunk boundaries (paired non-whitespace delete/insert).
```
1cddbc55 pages [22, 23, 24] content edits [('insert', 'non-ws'), ('insert', 'ws'), ('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 9 vs 10
22ee3e0a pages [29, 30] content edits [('insert', 'non-ws'), ('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 8 vs 8
2a371f58 pages [28, 29] content edits [('insert', 'non-ws'), ('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 8 vs 9
2a5553f6 pages [35, 36] content edits [] fields ['source_blocks_json'] source blocks 11 vs 11
451a5e1f pages [37] content edits [] fields ['source_blocks_json'] source blocks 3 vs 3
5045eeec pages [12, 13] content edits [('delete', 'non-ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 9 vs 6
5b33837b pages [18, 19, 20, 21, 22] content edits [('insert', 'non-ws'), ('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 16 vs 20
63ad1d39 pages [7, 8, 9] content edits [('delete', 'ws'), ('replace', 'ws'), ('replace', 'ws'), ('replace', 'ws'), ('replace', 'ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 16 vs 12
705d3249 pages [33, 34] content edits [('delete', 'non-ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 11 vs 8
7c9e343f pages [10, 11] content edits [('delete', 'non-ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 8 vs 10
7deda581 pages [11, 12] content edits [('delete', 'non-ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 9 vs 11
a2460b92 pages [24, 25, 26, 27] content edits [('insert', 'non-ws'), ('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 12 vs 10
aab0debb pages [38] content edits [] fields ['source_blocks_json'] source blocks 1 vs 1
bfcb78bd pages [34, 35] content edits [('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 7 vs 6
c40596e3 pages [9, 10] content edits [('delete', 'non-ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 13 vs 13
c872b65e pages [16, 17] content edits [('insert', 'non-ws'), ('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 11 vs 10
de4662b6 pages [31, 32, 33] content edits [('delete', 'non-ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 13 vs 12
e05fde0f pages [30, 31] content edits [('delete', 'non-ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 7 vs 9
ea00bc44 pages [14, 15] content edits [('insert', 'non-ws'), ('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 4 vs 15
fb19d943 pages [17, 18] content edits [('insert', 'non-ws'), ('delete', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 15 vs 13
fffdcc59 pages [13, 14] content edits [('delete', 'non-ws'), ('insert', 'non-ws')] fields ['content_ltks', 'content_sm_ltks', 'content_with_weight', 'id', 'img_id', 'page_num_int', 'position_int', 'source_blocks_json', 'top_int'] source blocks 15 vs 15
```

## 7. random.seed(0) and numpy.random.seed(0) in isolate() (temporary edit), three pairs (2026-10-06, evening)
NumPy is seeded after `isolate()` sets the BLAS thread variables, so the configured thread count still applies. A first attempt imported NumPy before that point; it was stopped and discarded.
```diff
                       TOKENIZERS_PARALLELISM="false")
+    import numpy; numpy.random.seed(0)  # TEMP experiment
```
`d6_selfcheck.py` on each pair, and across the first recordings of the pairs (the lab points are those of the section-3 re-ingest):
```
== npa
recordings: 49 and 49 chunks; same ids True; non-volatile fields that differ []; objects 49 and 49, equal True
  stable chunks (identical minus volatile in both recordings): 49 of 49 and 49
  stable objects (same key, size, sha in both recordings): 49 of 49 and 49; of those stored identically: 49
SELF-CONSISTENT
== npb
recordings: 49 and 49 chunks; same ids True; non-volatile fields that differ []; objects 49 and 49, equal True
  stable chunks (identical minus volatile in both recordings): 49 of 49 and 49
  stable objects (same key, size, sha in both recordings): 49 of 49 and 49; of those stored identically: 49
SELF-CONSISTENT
== npc
recordings: 49 and 49 chunks; same ids True; non-volatile fields that differ []; objects 49 and 49, equal True
  stable chunks (identical minus volatile in both recordings): 49 of 49 and 49
  stable objects (same key, size, sha in both recordings): 49 of 49 and 49; of those stored identically: 49
SELF-CONSISTENT
== cross-pair (1st recording of each)
  stable chunks (identical minus volatile in both recordings): 49 of 49 and 49 SELF-CONSISTENT  (npa vs npb)
  stable chunks (identical minus volatile in both recordings): 49 of 49 and 49 SELF-CONSISTENT  (npa vs npc)
  stable chunks (identical minus volatile in both recordings): 49 of 49 and 49 SELF-CONSISTENT  (npb vs npc)
```
Six recordings, one output. With `random` seeded alone, 1 of 5 pairs was identical (sections 2–4). On O1 the variance comes from draws on the global `random` and NumPy RNGs; on the vendored fork path those are the F-D6-2 sites (pdf_parser.py ~928, ~956, ~1692, ~1762; rag/nlp `random_choices`), and other in-process consumers are not excluded; NumPy was not seeded alone, so their shares are not separated. O2 was not re-recorded.

Classification (operator rule, 2026-10-06): seeding the process-global RNGs selects one outcome of the fork's randomized heuristics and leaves the heuristics unchanged; it is a workaround, not a fix. Both seeds were removed from the sidecar (the committed `random.seed(0)` of 05e6f6022 included). The fix belongs in the fork (F-D6-2).
