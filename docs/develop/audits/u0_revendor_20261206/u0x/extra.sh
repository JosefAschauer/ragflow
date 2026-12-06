#!/usr/bin/env bash
set -u
side=$1; R=$2; D=/tmp/claude-1000/s/326946751973/scratchpad/u0x; out=$D/out_$side
until grep -q "RERUN DONE" $out/progress.txt; do sleep 15; done
export LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision
for f in test/unit_test/api/apps/services/test_rc262_run_verification_cancel.py test/unit_test/rag/svr/task_executor_refactor/test_structure_merge_writes_inv303.py; do
  [ -f "$R/vision_sidecar/vendor/$f" ] || { echo "xlabsvc $f absent" >> $out/progress.txt; continue; }
  n=$(echo "$f" | tr / _); timeout 900 bash $D/forktest_ids.sh --lab-services "$R/vision_sidecar" "$f" > $out/labsvc/$n.txt 2>&1; echo "xlabsvc $f exit $?" >> $out/progress.txt
done
f=test/unit_test/api/apps/services/test_update_document_name_only.py; n=$(echo "$f" | tr / _)
timeout 900 bash $D/forktest_ids.sh "$R/vision_sidecar" "$f" > $out/alone/$n.txt 2>&1; echo "alone $f exit $?" >> $out/progress.txt
echo "EXTRA DONE" >> $out/progress.txt
