# Gate V acceptance 2: Gate D text self-consistency on the Gate V binary (2026-10-07)
Lab server and recording binary built at 8c803ef79 (LLD 20.1.8; --help for api/ingestor/admin), api/ingestor/admin recreated; the migration added fork_dataset_profile.vision_settings. Each document re-ingested live (rerun with delete), audited, exported, recorded twice with its stored fork_document_config, then d6_selfcheck.py. All three are text-only (vision off), so the vision request fields are null. Result: SELF-CONSISTENT, the same counts as the Gate D runs (s1 1 chunk/24 tokens; O1 Docling 44 chunks/45 objects; O2 Docling 58 chunks over three ranges/58 objects).

Driver:
```bash
#!/usr/bin/env bash
# Gate V acceptance 2: Gate D text self-consistency re-run on the Gate V binary (s1, O1/O2 Docling).
set -uo pipefail
P=/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad
A=/home/jo/rf/ragflow_go/docs/develop/audits/go_applier_20261003
OUT=/tmp/claude-1000/-home-jo-rf-ragflow-go/06dd5f99-6e6d-479d-ae7f-eae824cfe474/scratchpad/acc2
mkdir -p $OUT
sql() { bash $P/labsql.sh "$1"; }
for L in s1 o1-docling o2-docling; do
  read KB DOC < $P/d6-live/$L.ids
  case $L in s1) SRC=$P/d6-live/record-s1.pre-gate-v/source.pdf;; o1-docling) SRC=$P/oracle/dividing.pdf;; o2-docling) SRC=$P/oracle/conquest.pdf;; esac
  echo "== $L $(date +%T) rerun-with-delete $DOC"
  bash $P/labpy.sh /work/d6_ctl.py rerun-delete $L $DOC 2>&1 | tail -2
  for i in $(seq 1 720); do sleep 10; st=$(sql "SELECT status FROM ingestion_task WHERE document_id='$DOC'"); case "$st" in COMPLETED|FAILED|STOPPED) break;; esac; done
  echo "$(date +%T) status $st"
  bash $A/d6_audit.sh $DOC $P/labpy.sh > $OUT/$L-audit.txt 2>&1
  sed -n '/document (/,/inventory rows/p;/task log/,/qdrant/p' $OUT/$L-audit.txt
  bash $P/labpy.sh /work/export.py b6d5c4fe0e4445399d07b8102c27d857 $DOC /work/lab-$L-points.json 2>&1 | tail -1
  OV=$(docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N -e "$0"' "SELECT REPLACE(TO_BASE64(parser_config), CHAR(10), '') FROM fork_document_config WHERE doc_id='$DOC'" | base64 -d)
  timeout 7200 bash $P/record.sh $L $SRC "$OV" 2>&1 | tail -3
  python3 $A/d6_selfcheck.py $P/d6-live/record-$L/record-1.json $P/d6-live/record-$L/record-2.json $P/labwork/lab-$L-points.json $OUT/$L-audit.txt 2>&1 | tail -16
done
echo ALLDONE
```

Output:
```
== s1 11:06:59 rerun-with-delete ab3b97724fb54aa1bcbcef07760b5945
rerun-delete 200 0 success
11:08:54 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
1	1	1	24	107.1
-- knowledge base counters vs sums (doc_num chunk_num token_num | docs chunks tokens)
1	1	24	1	1	24
-- ingestion task
COMPLETED
-- ledger (from_page to_page progress)
0	3	1
-- inventory rows / document config rows
-- task log (event phase message)
1	0	Task is queued...
1	0	Task is running...
0	1	Page(1~3): 1 chunks
0	1	Page(1~3): indexed 1 chunks
2	0	Task completed.
-- qdrant text points / metadata point / metadata keys
1
--- PASS: TestManualRecordTheIndexedRun (129.57s)
PASS
/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-s1/record-1.json /tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-s1/record-2.json differ: byte 2836, line 80
recordings: 1 and 1 chunks; same ids True; non-volatile fields that differ []; objects 1 and 1, equal True
chunk ids: recorded 1, lab points 1, equal True
recorded fields absent or unequal in the lab over 1 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 1, 'text_lexical_generation_kwd': 1}
objects: recorded 1, stored 1, keys equal True, bytes equal True
bucket listing: listed 2 object(s); unaccounted 0
inventory rows outside the dataset bucket: 0
determinism:
  stable chunks (identical minus volatile in both recordings): 1 of 1 and 1
  stable chunks in the lab with all fields equal: 1 of 1
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 0; matching a variant of either recording exactly: 0
  stable objects (same key, size, sha in both recordings): 1 of 1 and 1; of those stored identically: 1
SELF-CONSISTENT
== o1-docling 11:11:06 rerun-with-delete ed914b5f3b2347bab65db61001925849
rerun-delete 200 0 success
11:13:51 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
1	1	44	12027	151.1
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
--- PASS: TestManualRecordTheIndexedRun (197.25s)
PASS
/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o1-docling/record-1.json /tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o1-docling/record-2.json differ: byte 1094, line 36
recordings: 44 and 44 chunks; same ids True; non-volatile fields that differ []; objects 45 and 45, equal True
chunk ids: recorded 44, lab points 44, equal True
recorded fields absent or unequal in the lab over 44 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 44, 'text_lexical_generation_kwd': 44}
objects: recorded 45, stored 45, keys equal True, bytes equal True
bucket listing: listed 46 object(s); unaccounted 0
inventory rows outside the dataset bucket: 0
determinism:
  stable chunks (identical minus volatile in both recordings): 44 of 44 and 44
  stable chunks in the lab with all fields equal: 44 of 44
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 0; matching a variant of either recording exactly: 0
  stable objects (same key, size, sha in both recordings): 45 of 45 and 45; of those stored identically: 45
SELF-CONSISTENT
== o2-docling 11:17:19 rerun-with-delete d523fbccf0bb4f28a67085c285c19856
rerun-delete 200 0 success
11:23:43 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
1	1	58	11850	374.4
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
--- PASS: TestManualRecordTheIndexedRun (476.99s)
PASS
/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o2-docling/record-1.json /tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o2-docling/record-2.json differ: byte 1172, line 36
recordings: 58 and 58 chunks; same ids True; non-volatile fields that differ []; objects 58 and 58, equal True
chunk ids: recorded 58, lab points 58, equal True
recorded fields absent or unequal in the lab over 58 common chunks: {}
applier additions (lab-only fields) by name and chunk count: {'available_int': 58, 'text_lexical_generation_kwd': 58}
objects: recorded 58, stored 58, keys equal True, bytes equal True
bucket listing: listed 59 object(s); unaccounted 0
inventory rows outside the dataset bucket: 0
determinism:
  stable chunks (identical minus volatile in both recordings): 58 of 58 and 58
  stable chunks in the lab with all fields equal: 58 of 58
  stable ids missing from the lab: []
  stable ids that differ from the lab (field names): {}
  lab chunks outside the stable set: 0; matching a variant of either recording exactly: 0
  stable objects (same key, size, sha in both recordings): 58 of 58 and 58; of those stored identically: 58
SELF-CONSISTENT
ALLDONE
```
