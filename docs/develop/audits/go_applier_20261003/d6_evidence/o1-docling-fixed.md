# O1 Docling after d1c9fd00f (rerun-with-delete, audit, re-export, two recordings, self-check, compare)
```
15:15:04 rerun-with-delete o1-docling ed914b5f3b2347bab65db61001925849
rerun-delete 200 0 success
15:17:36 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
1	1	44	12027	147.5
-- knowledge base counters vs sums (doc_num chunk_num token_num | docs chunks tokens)
1	44	12027	1	44	12027
-- ingestion task
COMPLETED
-- ledger (from_page to_page progress)
0	38	1
-- inventory rows / document config rows
-- task log (event phase message)
1	0	Task is queued...
1	0	Task is running...
0	1	Page(1~38): 44 chunks
0	1	Page(1~38): indexed 44 chunks
2	0	Task completed.
-- qdrant text points / metadata point / metadata keys
44
--- PASS: TestManualRecordTheIndexedRun (197.24s)
PASS
$SCRATCH/d6-live/record-o1-docling/record-1.json $SCRATCH/d6-live/record-o1-docling/record-2.json differ: byte 1093, line 36
recordings: 44 and 44 chunks; same ids True; non-volatile fields that differ []; objects 45 and 45, equal True
chunk ids: recorded 44, lab points 44, equal True
recorded fields absent or unequal in the lab over 44 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 44, 'text_lexical_generation_kwd': 44}
objects: recorded 45, stored 45, keys equal True, bytes equal True
determinism:
  stable chunks (identical minus volatile in both recordings): 44 of 44 and 44
  stable chunks in the lab with all fields equal: 44 of 44
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 0; matching a variant of either recording exactly: 0
  stable objects (same key, size, sha in both recordings): 45 of 45 and 45; of those stored identically: 45
SELF-CONSISTENT
in scope: production 29, lab 30
matched keys 23; production only [(11, 1), (16, 0), (20, 0), (23, 0), (25, 0), (37, 1)]; lab only [(7, 1), (9, 0), (14, 0), (19, 0), (22, 0), (24, 0), (26, 0)]
fields equal over matched keys: {"content_with_weight": 6, "content_ltks": 8, "content_sm_ltks": 8, "title_tks": 23, "title_sm_tks": 23, "page_num_int": 5, "position_int": 3, "top_int": 3, "available_int": 0, "source_blocks_json": 0, "img_id": 23}
whole-scope text similarity 0.9584; identical False; sha prod 892eb31627 lab 8919792f73
```
