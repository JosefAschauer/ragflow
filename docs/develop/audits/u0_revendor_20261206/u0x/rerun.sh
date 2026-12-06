#!/usr/bin/env bash
# rerun.sh <side> <repo>: batches minus non-collecting files; those files alone with --lab-services; trigger alone-runs
set -u
side=$1; R=$2; D=/tmp/claude-1000/s/326946751973/scratchpad/u0x; out=$D/out_$side; mkdir -p $out/alone $out/labsvc
export LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision
cat $D/coll_*_$side.txt | sort -u > $D/labsvc.$side.list
for g in chunk_misc chunk_api chunk_rag; do
  grep -v -x -F -f $D/labsvc.$side.list $D/$g.$side.list > $D/$g.$side.r2.list
  timeout 5400 bash $D/forktest_ids.sh "$R/vision_sidecar" $(cat $D/$g.$side.r2.list) > $out/ft_${g}_r2.txt 2>&1
  echo "ft ${g}_r2 exit $? $(date -Is)" >> $out/progress.txt
done
while read -r f; do [ -n "$f" ] || continue; n=$(echo "$f" | tr / _)
  timeout 900 bash $D/forktest_ids.sh --lab-services "$R/vision_sidecar" "$f" > $out/labsvc/$n.txt 2>&1; echo "labsvc $f exit $?" >> $out/progress.txt
done < $D/labsvc.$side.list
for f in test/unit_test/api/apps/services/test_delete_datasets.py test/unit_test/rag/prompts/test_vision_figure_prompt.py test/unit_test/rag/prompts/test_generator_message_fit_in.py test/unit_test/rag/app/test_gaussdb_table_chunk_column_roles.py; do
  [ -f "$R/vision_sidecar/vendor/$f" ] || { echo "alone $f absent" >> $out/progress.txt; continue; }
  n=$(echo "$f" | tr / _); timeout 900 bash $D/forktest_ids.sh "$R/vision_sidecar" "$f" > $out/alone/$n.txt 2>&1; echo "alone $f exit $?" >> $out/progress.txt
done
echo "RERUN DONE" >> $out/progress.txt
