#!/usr/bin/env bash
# watchdog3.sh OUTDIR — 1 s: GPU memory.used > 23500 MiB -> stop the five throwaway documents once, log it. Ends at OUTDIR/stop.
O=$1; M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/m2; . $M/lib.sh
while [ ! -e $O/stop ]; do
  u=$(timeout 5 nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1 | tr -d ' ')
  if [ -n "$u" ] && [ "$u" -gt 23500 ]; then
    echo "$(date -u +%FT%TZ) watchdog: GPU $u MiB > 23500, stopping" >> $O/timeline.txt
    echo "{\"doc_ids\":[\"$DMAIN\",\"$DO1\",\"$DO2\",\"$DO3\",\"$DO4\"]}" | J -X POST --data-binary @- $B/datasets/$KB/documents/stop >> $O/timeline.txt; echo >> $O/timeline.txt
    touch $O/watchdog_fired; exit 0
  fi
  sleep 1
done
