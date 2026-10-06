## o1-docling
```
--- PASS: TestManualRecordTheIndexedRun (142.97s)
PASS
/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o1-docling/record-1.json /tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o1-docling/record-2.json differ: byte 1094, line 36
```
```
recordings: 6 and 6 chunks; same ids True; non-volatile fields that differ []
chunk ids: recorded 6, lab points 6, equal True
fields unequal over 6 common chunks: {}
objects: recorded 7, stored 7, keys equal True, bytes equal True
SELF-CONSISTENT
selfcheck rc=0
```
## o1-deepdoc
record.sh rc=1
```
--- PASS: TestManualRecordTheIndexedRun (425.97s)
PASS
/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o1-deepdoc/record-1.json /tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o1-deepdoc/record-2.json differ: byte 557, line 13
```
```
recordings: 49 and 49 chunks; same ids False; non-volatile fields that differ ['source_blocks_json']
chunk ids: recorded 49, lab points 49, equal False
fields unequal over 31 common chunks: {}
objects: recorded 49, stored 49, keys equal False, bytes equal False
LAB DEFECT: the two recordings differ beyond the volatile fields; ids recorded only ['1cddbc55a36a5a59', '22ee3e0a0960da0a', '2a371f58a12d2fa2', '5045eeec4b4d798c', '5b33837b3b1f5aed'], lab only ['08377df606351e1f', '088c66595769deda', '0acb0924e2590d07', '1c995c9cf9e1a5ab', '1edaf97248dae208']; stored objects differ from the sidecar's objects
selfcheck rc=1
```
## o2-docling
record.sh rc=1
```
--- PASS: TestManualRecordTheIndexedRun (454.18s)
PASS
/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o2-docling/record-1.json /tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o2-docling/record-2.json differ: byte 1171, line 36
```
```
recordings: 25 and 25 chunks; same ids True; non-volatile fields that differ []
chunk ids: recorded 25, lab points 25, equal True
fields unequal over 25 common chunks: {}
objects: recorded 25, stored 25, keys equal True, bytes equal True
SELF-CONSISTENT
selfcheck rc=0
```
## o2-deepdoc
record.sh rc=1
```
--- PASS: TestManualRecordTheIndexedRun (795.63s)
PASS
/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o2-deepdoc/record-1.json /tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad/d6-live/record-o2-deepdoc/record-2.json differ: byte 2315, line 42
```
```
recordings: 39 and 39 chunks; same ids False; non-volatile fields that differ []
chunk ids: recorded 39, lab points 39, equal False
fields unequal over 34 common chunks: {}
objects: recorded 39, stored 39, keys equal False, bytes equal False
LAB DEFECT: the two recordings differ beyond the volatile fields; ids recorded only ['2f2eae4925efd321', '89d6f4ea4c47b4a1', 'aa99b3dde7f11ff3', 'dc761ae68b9e7a37', 'f95d452a9bbcac15'], lab only ['178ecec57cf63537', '58241e1cae9683a0', '5dde0990bbd1e378', '837307bcd73d3d5f', 'ad72215620f215fb']; stored objects differ from the sidecar's objects
selfcheck rc=1
```
ALLDONE
