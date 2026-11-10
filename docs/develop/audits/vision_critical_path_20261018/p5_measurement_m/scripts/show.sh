#!/usr/bin/env bash
# show.sh STATE — analyze and print one state
M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/m; cd $M; . lib.sh
tail -3 out/$1/timeline.txt
python3 -I analyze.py out/$1 $DMAIN > out/$1/summary.json
python3 -c "
import json;d=json.load(open('out/$1/summary.json'))
for k,v in d['docs'].items(): print(k[:8], {x:v[x] for x in v if not x.endswith('_list')}); print('  idle',v['idle_list']); print('  index',v['index_list']); print('  range',v['per_range_list'])
print(d['samples']); print(d['lookahead_lines'])"
grep -v -i 'look-ahead"' out/$1/ingestor-log-filtered.txt | grep -i -E 'warn|error|panic|traceback|drift' | head -5
