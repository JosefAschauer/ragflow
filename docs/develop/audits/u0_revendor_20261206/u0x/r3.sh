#!/usr/bin/env bash
set -u
side=$1; R=$2; D=/tmp/claude-1000/s/326946751973/scratchpad/u0x; out=$D/out_$side
export LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision
grep -v -x test/unit_test/api/test_sse_response_timeout.py $D/chunk_api.$side.r2.list > $D/chunk_api.$side.r3.list
grep -v -x test/unit_test/rag/graphrag/test_checkpoint_resume.py $D/chunk_rag.$side.r2.list > $D/chunk_rag.$side.r3.list
for g in chunk_api chunk_rag; do
  timeout 5400 bash $D/forktest_ids.sh "$R/vision_sidecar" $(cat $D/$g.$side.r3.list) > $out/ft_${g}_r3.txt 2>&1
  echo "ft ${g}_r3 exit $? $(date -Is)" >> $out/progress.txt
done
timeout 900 bash $D/forktest_ids.sh --lab-services "$R/vision_sidecar" test/unit_test/api/test_sse_response_timeout.py > $out/labsvc/test_unit_test_api_test_sse_response_timeout.py.txt 2>&1
echo "labsvc sse_response_timeout exit $?" >> $out/progress.txt
echo "R3 DONE" >> $out/progress.txt
