#!/usr/bin/env bash
# Unit 7b P1 step 6 of design.md §5 (lab only): naive parse of the queued txt plus one PDF on the upstream
# throwaway dataset, then dataset search (step 4) must find a chunk of each. Needs the ingestor on the unit 7b
# binary. Never prints the token. Usage: p1_u7b_step6.sh <out-dir>.
set -u
OUT=$1
. /home/jo/rf/ragflow_go/docs/develop/audits/unit7_create_form_20261117/p1_20261117/lib_api.sh
UP=6c2e070eb49f4c1393a4b40569206f17      # P1 upstream throwaway (tenant 18ae…, jina-v4@default@HuggingFace)
TXT=30f9d8d2bdf141f18270a0be36bf5835     # acupoints.txt, failed on the pre-7b ingestor ("api key is required")
PDF_SRC=/home/jo/rf/ragflow_go/test/benchmark/test_docs/Doc1.pdf   # 2-page ReportLab text PDF, 2.6 KB
Q=http://172.20.0.2:6333                 # qdrant-go by container IP (never localhost:6333: production)

snapshot() { # name, points_count, sha256 of the collection config
  curl -s -m 10 $Q/collections | python3 -I -c "import sys,json; [print(c['name']) for c in json.load(sys.stdin)['result']['collections']]" |
  while read -r n; do
    curl -s -m 10 "$Q/collections/$n" | python3 -I -c "
import sys,json,hashlib; d=json.load(sys.stdin)['result']
print('$n', d['points_count'], hashlib.sha256(json.dumps(d['config'],sort_keys=True).encode()).hexdigest()[:16], sep='\t')"
  done
}
doc() { call "$API/datasets/$UP/documents?id=$1" | j "d['data']['docs'][0]$2"; }

snapshot > "$OUT/snapshot_before.tsv"

# Upload the PDF.
R=$(call -F "file=@$PDF_SRC;filename=u7b_step6.pdf" "$API/datasets/$UP/documents")
check "upload the PDF" "$(echo "$R" | j "d['code']")" 0
PDF=$(echo "$R" | j "d['data'][0]['id']")
echo "pdf id: $PDF"

# Parse both with the dataset's naive (general) pipeline.
R=$(jpost "$API/datasets/$UP/documents/parse" "{\"document_ids\":[\"$TXT\",\"$PDF\"]}")
echo "parse: $(echo "$R" | j "{k: d.get(k) for k in ('code','message')}")"
check "parse accepted" "$(echo "$R" | j "d['code']")" 0

# Wait (bounded, 15 min) until both leave the active states.
for i in $(seq 1 90); do
  S1=$(doc $TXT "['ingestion_status']"); S2=$(doc $PDF "['ingestion_status']")
  case "$S1 $S2" in *CREATED*|*SCHEDULED*|*RUNNING*|*STOPPING*) sleep 10 ;; *) break ;; esac
done
for D in $TXT $PDF; do
  echo "doc $D: $(doc $D "['ingestion_status'], d['data']['docs'][0]['chunk_count'], (d['data']['docs'][0].get('latest_ingestion_event') or {}).get('message','')[:300]")"
  check "parse of $D succeeded" "$(doc $D "['ingestion_status']")" COMPLETED
  check "parse of $D has chunks" "$(doc $D "['chunk_count'] > 0")" True
done

# Step 4 again: dataset search with each document's first chunk text must return a chunk of that document.
for D in $TXT $PDF; do
  QTXT=$(call "$API/datasets/$UP/documents/$D/chunks?page_size=1" | j "' '.join(d['data']['chunks'][0]['content'].split()[:12])")
  echo "query for $D: $QTXT"
  R=$(jpost "$API/datasets/$UP/search" "$(python3 -I -c 'import json,sys; print(json.dumps({"question": sys.argv[1]}))' "$QTXT")")
  check "dataset search answers ($D)" "$(echo "$R" | j "d['code']")" 0
  check "dataset search finds a chunk of $D" "$(echo "$R" | j "any(c.get('document_id')=='$D' for c in d['data']['chunks'])")" True
done

snapshot > "$OUT/snapshot_after.tsv"
echo "--- snapshot diff (before -> after)"
diff "$OUT/snapshot_before.tsv" "$OUT/snapshot_after.tsv"
echo "pdf_id=$PDF"
echo "FAILS=$FAILS"
