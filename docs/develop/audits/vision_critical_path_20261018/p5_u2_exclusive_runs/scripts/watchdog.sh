#!/usr/bin/env bash
# watchdog.sh OUTDIR DOC_ID DATASET_ID CGROUP_DIR — every 1 s. No load set, so no stage 1. Stage 2: GPU used > 23500 MiB
# for 15 consecutive s, or ingestor memory.current - file > 19.5 GiB -> stop DOC_ID: POST
# /datasets/DATASET_ID/documents/stop {"document_ids":[DOC_ID]}, retried every 1 s until the response carries "code":0
# (bounded: 600 attempts); OUTDIR/watchdog_stage2 is touched only on success, OUTDIR/watchdog_stop_failed when every
# attempt failed. Fires once. Ends at OUTDIR/stop or OUTDIR/watchdog_off (the driver touches it when the parse task is
# terminal: a stop cannot reach the enrichment child, the samplers keep recording it).
O=$1; DOC=$2; DS=$3; CG=$4; . "$(dirname "$(readlink -f "$0")")/lib.sh"
LIM=20937965568; hi=0
echo "$(date -u +%FT%TZ) watchdog on: doc $DOC dataset $DS, stage 2 at nonreclaim > $LIM B or GPU > 23500 MiB for 15 s" >> $O/timeline.txt
while [ ! -e $O/stop ] && [ ! -e $O/watchdog_off ]; do
  u=$(timeout 5 nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1 | tr -d ' ')
  cur=$(cat $CG/memory.current 2>/dev/null); fl=$(awk '$1=="file"{print $2}' $CG/memory.stat 2>/dev/null)
  nr=0; [ -n "$cur" ] && [ -n "$fl" ] && nr=$((cur - fl))
  g=0; [ -n "$u" ] && [ "$u" -gt 23500 ] 2>/dev/null && g=1
  if [ $g = 1 ]; then hi=$((hi+1)); else hi=0; fi
  if [ $hi -ge 15 ] || [ $nr -gt $LIM ]; then
    echo "$(date -u +%FT%TZ) WATCHDOG stage 2: GPU ${u} MiB (${hi} s high), nonreclaim $nr B; stopping $DOC" >> $O/timeline.txt
    for i in $(seq 1 600); do
      r=$(AJ POST /datasets/$DS/documents/stop "{\"document_ids\":[\"$DOC\"]}" 2>&1)
      echo "$(date -u +%FT%TZ) watchdog stop attempt $i: $(printf '%s' "$r" | head -c 400)" >> $O/timeline.txt
      case "$r" in *'"code":0'*) touch $O/watchdog_stage2; exit 0;; esac
      sleep 1
    done
    touch $O/watchdog_stop_failed; exit 1
  fi
  sleep 1
done
