#!/usr/bin/env bash
# Unit 7b P1 re-run, steps 2-5 and 7 of design.md §5 (lab only). Never prints the token.
# Usage: p1_u7b.sh <out-dir>. Step 6 (parse) needs the ingestor on the unit 7b binary; it runs separately.
set -u
OUT=$1
. /home/jo/rf/ragflow_go/docs/develop/audits/unit7_create_form_20261117/p1_20261117/lib_api.sh
UP=6c2e070eb49f4c1393a4b40569206f17      # P1 upstream throwaway (tenant 18ae…, jina-v4@default@HuggingFace)
UPDOC=08ffb5ed2ba44178bfc3fe41dd116dff   # its document without chunks
FORK=415b04a62bad11f1b4cf95d41b044d0b    # TCM fork dataset of the same tenant
Q=http://172.20.0.2:6333                 # qdrant-go by container IP (never localhost:6333: production)
TAG=u7bp1$(date +%H%M%S)

snapshot() { # name, points_count, sha256 of the collection config
  curl -s -m 10 $Q/collections | python3 -I -c "import sys,json; [print(c['name']) for c in json.load(sys.stdin)['result']['collections']]" |
  while read -r n; do
    curl -s -m 10 "$Q/collections/$n" | python3 -I -c "
import sys,json,hashlib; d=json.load(sys.stdin)['result']
print('$n', d['points_count'], hashlib.sha256(json.dumps(d['config'],sort_keys=True).encode()).hexdigest()[:16], sep='\t')"
  done
}

# 2. Before snapshot.
snapshot > "$OUT/snapshot_before.tsv"

# 3. Add-chunk on the upstream dataset embeds through the jina runtime.
TEXT="unit7b probe $TAG: the Zusanli point lies below the knee on the stomach meridian"
R=$(jpost "$API/datasets/$UP/documents/$UPDOC/chunks" "{\"content\":\"$TEXT\"}")
echo "add-chunk: $(echo "$R" | j "{k: d.get(k) for k in ('code','message')}")"
check "add-chunk on the upstream dataset" "$(echo "$R" | j "d['code']")" 0
CID=$(echo "$R" | j "d['data']['chunk']['id']" 2>/dev/null)
echo "chunk id: $CID"

# 4. Dataset search finds the chunk.
R=$(jpost "$API/datasets/$UP/search" "{\"question\":\"Zusanli below the knee\"}")
check "dataset search answers" "$(echo "$R" | j "d['code']")" 0
check "dataset search finds the chunk" "$(echo "$R" | j "any('$TAG' in (c.get('content') or '') for c in d['data']['chunks'])")" True

# 5. /api/v1/retrieval by kind.
R=$(jpost "$API/retrieval" "{\"dataset_ids\":[\"$UP\"],\"question\":\"Zusanli below the knee\"}")
check "retrieval, upstream dataset: upstream answer" "$(echo "$R" | j "d['code']")" 0
check "retrieval, upstream dataset: finds the chunk" "$(echo "$R" | j "any('$TAG' in (c.get('content') or '') for c in d['data']['chunks'])")" True
R=$(jpost "$API/retrieval" "{\"dataset_ids\":[\"$FORK\"],\"question\":\"Zusanli\"}")
check "retrieval, fork dataset: fork answer" "$(echo "$R" | j "d['code']")" 0
check "retrieval, fork dataset: chunks" "$(echo "$R" | j "len(d['data']['chunks']) > 0")" True
R=$(jpost "$API/retrieval" "{\"dataset_ids\":[\"$FORK\",\"$UP\"],\"question\":\"Zusanli\"}")
echo "mixed: $(echo "$R" | j "{k: d.get(k) for k in ('code','message')}")"
check "retrieval, mixed: the fork's fork_profile refusal" "$(echo "$R" | j "'must carry the fork profile' in (d.get('message') or '')")" True
R=$(curl -s -m 60 -H 'Content-Type: application/json' -d "{\"dataset_ids\":[\"$UP\"],\"question\":\"Zusanli\"}" "$API/retrieval")
echo "unauthenticated: $(echo "$R" | j "{k: d.get(k) for k in ('code','message')}")"
check "retrieval, unauthenticated: the fork's envelope (code 401)" "$(echo "$R" | j "d['code']")" 401

# 7. After snapshot.
snapshot > "$OUT/snapshot_after.tsv"
echo "--- snapshot diff (before -> after)"
diff "$OUT/snapshot_before.tsv" "$OUT/snapshot_after.tsv"
echo "chunk_id=$CID tag=$TAG"
echo "FAILS=$FAILS"
