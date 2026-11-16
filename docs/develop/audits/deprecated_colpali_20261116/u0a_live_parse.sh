#!/usr/bin/env bash
# U0a live check (lab only): one real parse of a 24-page PDF with tables on the transformers 5.23 runtime, in a
# throwaway dataset that is deleted afterwards. Prints ids and states; never the token.
set -u
API=http://172.31.250.11:9380/api/v1
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
umask 077
printf 'Authorization: Bearer %s\n' "$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)" > "$W/h"
. /home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/p5_u2_admission_runs/scripts/lib.sh
j() { python3 -I -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
call() { curl -s -m 120 -H @"$W/h" "$@"; }
PDF=${1:-/home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/artifact_enrichment/p4_a2/stux_p138-161.pdf}
D=$(call -H 'Content-Type: application/json' -d "{\"name\":\"u0a_live_$(date +%H%M%S)\",\"embedding_model\":\"jinaai/jina-embeddings-v4@default@HuggingFace\",\"parser_config\":{\"layout_recognize\":\"Docling\"}}" $API/datasets | j "d['data']['id']")
DOC=$(call -F "file=@$PDF" $API/datasets/$D/documents | j "d['data'][0]['id']")
echo "D=$D DOC=$DOC parser=$(SQL "select parser_id from document where id='$DOC'")"
echo "parse: $(call -H 'Content-Type: application/json' -d "{\"document_ids\":[\"$DOC\"]}" $API/datasets/$D/chunks | head -c 120)"
for i in $(seq 1 180); do r=$(SQL "select progress,chunk_num from document where id='$DOC'"); case "$r" in 1*|-1*) break;; esac; sleep 10; done
echo "final progress/chunks: $r"
echo "progress_msg tail: $(SQL "select right(progress_msg,300) from document where id='$DOC'" | tr '\n' ' ')"
call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$D\"]}" $API/datasets >/dev/null; sleep 3
echo "rows left: $(SQL "select count(*) from document where kb_id='$D'")"
