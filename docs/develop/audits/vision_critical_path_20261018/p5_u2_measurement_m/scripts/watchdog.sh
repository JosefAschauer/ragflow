#!/usr/bin/env bash
# watchdog.sh OUTDIR LARGE_DOC_ID|- — 1 s. Stage 1: GPU used > 23500 MiB or ingestor memory.current - file > 17.0 GiB
# -> stop the throwaway load documents of OUTDIR/load_ids (once). Stage 2 (after stage 1): GPU > 23500 MiB for 15 consecutive s or
# memory.current - file > 19.5 GiB -> stop the large TCM document (once). Any fire ends the valid M window.
O=$1; LG=$2; M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/u2m; . $M/lib.sh
C=ragflow-go-app-ingestor-1; CG=/sys/fs/cgroup/system.slice/docker-$(docker inspect -f '{{.Id}}' $C).scope
TCM=415b04a62bad11f1b4cf95d41b044d0b; hi=0
while [ ! -e $O/stop ]; do
  u=$(timeout 5 nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1 | tr -d ' ')
  cur=$(cat $CG/memory.current); fl=$(awk '$1=="file"{print $2}' $CG/memory.stat); nr=$((cur - fl))
  g=0; [ -n "$u" ] && [ "$u" -gt 23500 ] && g=1
  if [ $g = 1 ]; then hi=$((hi+1)); else hi=0; fi
  if [ ! -e $O/watchdog_stage1 ] && { [ $g = 1 ] || [ $nr -gt 18253611008 ]; }; then
    touch $O/watchdog_stage1; touch $O/keeper_stop
    echo "$(date -u +%FT%TZ) WATCHDOG stage 1: GPU ${u} MiB, nonreclaim $nr B; stopping the load documents" >> $O/timeline.txt
    echo "{\"document_ids\":[\"$(cat $O/load_ids | sed "s/ /\\\",\\\"/g")\"]}" | J -X POST --data-binary @- $B/datasets/$KB/documents/stop >> $O/timeline.txt; echo >> $O/timeline.txt
  elif [ -e $O/watchdog_stage1 ] && [ ! -e $O/watchdog_stage2 ] && [ "$LG" != - ] && { [ $hi -ge 15 ] || [ $nr -gt 20937965568 ]; }; then
    touch $O/watchdog_stage2
    echo "$(date -u +%FT%TZ) WATCHDOG stage 2: GPU ${u} MiB (${hi} s high), nonreclaim $nr B; stopping the large document" >> $O/timeline.txt
    echo "{\"document_ids\":[\"$LG\"]}" | J -X POST --data-binary @- $B/datasets/$TCM/documents/stop >> $O/timeline.txt; echo >> $O/timeline.txt
  fi
  sleep 1
done
