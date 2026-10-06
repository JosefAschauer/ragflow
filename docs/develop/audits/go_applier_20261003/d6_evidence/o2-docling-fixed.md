# O2 Docling after d1c9fd00f (rerun-with-delete, audit, re-export, two recordings, self-check, compare)
```
15:25:18 rerun-with-delete o2-docling d523fbccf0bb4f28a67085c285c19856
rerun-delete 200 0 success
15:32:01 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
1	1	58	11850	391.4
-- knowledge base counters vs sums (doc_num chunk_num token_num | docs chunks tokens)
1	58	11850	1	58	11850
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
0	1	Page(97~108): 22 chunks
0	1	Page(97~108): indexed 22 chunks
0	1	Page(109~120): 17 chunks
0	1	Page(109~120): indexed 17 chunks
0	1	Page(121~132): 19 chunks
0	1	Page(121~132): indexed 19 chunks
2	0	Task completed.
-- qdrant text points / metadata point / metadata keys
58
--- PASS: TestManualRecordTheIndexedRun (483.57s)
PASS
$SCRATCH/d6-live/record-o2-docling/record-1.json $SCRATCH/d6-live/record-o2-docling/record-2.json differ: byte 1172, line 36
recordings: 58 and 58 chunks; same ids True; non-volatile fields that differ []; objects 58 and 58, equal True
chunk ids: recorded 58, lab points 58, equal True
recorded fields absent or unequal in the lab over 58 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 58, 'text_lexical_generation_kwd': 58}
objects: recorded 58, stored 58, keys equal True, bytes equal True
determinism:
  stable chunks (identical minus volatile in both recordings): 58 of 58 and 58
  stable chunks in the lab with all fields equal: 58 of 58
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 0; matching a variant of either recording exactly: 0
  stable objects (same key, size, sha in both recordings): 58 of 58 and 58; of those stored identically: 58
SELF-CONSISTENT
in scope: production 26, lab 38
matched keys 24; production only [(115, 0), (117, 0)]; lab only [(100, 0), (101, 1), (101, 2), (105, 0), (108, 0), (112, 1), (113, 0), (116, 0), (116, 1), (119, 0), (121, 1), (124, 0), (127, 0), (130, 0)]
fields equal over matched keys: {"content_with_weight": 0, "content_ltks": 0, "content_sm_ltks": 0, "title_tks": 0, "title_sm_tks": 0, "page_num_int": 0, "position_int": 0, "top_int": 0, "available_int": 24, "source_blocks_json": 0, "img_id": 24}
whole-scope text similarity 0.8415; identical False; sha prod 03ca69d9b4 lab 1170ef9177
```
