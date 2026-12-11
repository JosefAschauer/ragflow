# rows.sh <kb> <out>: every point's kind summary in the dataset's lab collection (qdrant-go by container IP)
kb=$1; out=$2
timeout 20 curl -s -X POST http://172.20.0.2:6333/collections/chunks_ragflow_18ae692a25c011f0b40b0242ac140007_$kb/points/scroll -H 'Content-Type: application/json' -d '{"limit":500,"with_payload":true,"with_vector":false}' > "$out"
python3 -c "
import json,sys,collections
d=json.load(open(sys.argv[1]))['result']['points']
c=collections.Counter()
for p in d:
  q=p['payload']; k=q.get('knowledge_graph_kwd') or q.get('page_type_kwd') or q.get('compile_kwd') or 'chunk'
  c[(str(k), 'kb' if q.get('doc_id')==sys.argv[2] else 'doc', str(q.get('available_int')))]+=1
print(len(d),'points'); [print(' ',k,v) for k,v in sorted(c.items())]
" "$out" "$kb"
