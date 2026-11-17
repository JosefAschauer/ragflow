#!/usr/bin/env bash
# Unit 7 P1 cells that need no embedding call (lab only). Never prints the token.
set -u
. "$(dirname "$0")/lib_api.sh"
UP=$1           # the upstream throwaway dataset (kept for the parse re-run)
FORK=415b04a62bad11f1b4cf95d41b044d0b   # TCM fork dataset of this tenant
EMB='jinaai/jina-embeddings-v4@default@HuggingFace'
TAG=u7p1n$(date +%H%M%S)

# 1. Fork create: dataset_kind=fork and absent (fork mode) both write a profile row.
for K in fork absent; do
  Q=""; [ $K = fork ] && Q="?dataset_kind=fork"
  R=$(jpost "$API/datasets$Q" "{\"name\":\"${TAG}_$K\",\"embedding_model\":\"$EMB\"}")
  F=$(echo "$R" | j "d['data']['id']" 2>/dev/null)
  check "fork create ($K) accepted" "$(echo "$R" | j "d['code']")" 0
  check "fork create ($K) has a profile row" "$(SQL "select count(*) from fork_dataset_profile where kb_id='$F'")" 1
  eval "F_$K=$F"
done
check "dataset_kind unknown refused" "$(jpost "$API/datasets?dataset_kind=other" "{\"name\":\"${TAG}_x\"}" | j "d['code']")" 101

# 2. Mixed retrieval refused with the recorded wording.
R=$(jpost "$API/retrieval" "{\"dataset_ids\":[\"$FORK\",\"$UP\"],\"question\":\"Zusanli\"}")
check "mixed retrieval refused" "$(echo "$R" | j "'fork_profile_mixed' in d.get('message','')")" True

# 3. Feature gates by name on the upstream dataset.
R=$(call "$API/datasets/$UP/navigation?keywords=zusanli")
check "nav keyword search refused by name" "$(echo "$R" | j "'nav_keyword_search is not available' in d.get('message','')")" True
R=$(call "$API/datasets/$UP/artifacts/graph?keywords=zusanli")
check "wiki graph keyword search refused by name" "$(echo "$R" | j "'wiki_graph_keyword_search is not available' in d.get('message','')")" True
# The same reads on the fork dataset are not refused by a gate.
R=$(call "$API/datasets/$FORK/navigation?keywords=zusanli")
check "fork nav keyword search not gated" "$(echo "$R" | j "'is not available for dataset' in d.get('message','')")" False

# 4. Delete a never-indexed upstream dataset and the two fork throwaways.
R=$(jpost "$API/datasets?dataset_kind=upstream" "{\"name\":\"${TAG}_del\",\"embedding_model\":\"$EMB\",\"parse_type\":1,\"parser_id\":\"naive\"}")
U2=$(echo "$R" | j "d['data']['id']")
check "second upstream create, no profile row" "$(SQL "select count(*) from fork_dataset_profile where kb_id='$U2'")" 0
R=$(call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$U2\",\"$F_fork\",\"$F_absent\"]}" $API/datasets)
check "delete three throwaways" "$(echo "$R" | j "d['code']")" 0
check "no knowledgebase rows left" "$(SQL "select count(*) from knowledgebase where id in ('$U2','$F_fork','$F_absent') and status='1'")" 0
check "no profile rows left" "$(SQL "select count(*) from fork_dataset_profile where kb_id in ('$F_fork','$F_absent')")" 0
echo "FAILS=$FAILS"
