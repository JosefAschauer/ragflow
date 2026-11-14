#!/usr/bin/env bash
# tmp1s.sh OUTDIR MAXSECONDS — about every 1 s: the ingestor's /tmp use (df -k inside the container) and the number of
# /tmp/docling entries. 200 ms is not feasible through docker exec; mem200.tsv's shmem is the 200 ms proxy (tmpfs pages
# are shmem). Stops at OUTDIR/stop or MAXSECONDS.
O=$1; END=$(( $(date +%s) + $2 )); C=ragflow-go-app-ingestor-1
echo -e "epoch_ms\ttmp_used_kb\tdocling_entries" > $O/tmp1s.tsv
while [ ! -e $O/stop ] && [ "$(date +%s)" -lt $END ]; do
  t0=$(date +%s%N)
  r=$(timeout 5 docker exec $C sh -c 'echo $(df -k /tmp | tail -1 | awk "{print \$3}") $(ls /tmp/docling 2>/dev/null | wc -l)')
  echo -e "$((t0/1000000))\t$(echo $r | tr ' ' '\t')" >> $O/tmp1s.tsv
  el=$(( ($(date +%s%N) - t0) / 1000000 )); [ $el -lt 1000 ] && sleep $(printf '0.%03d' $((1000-el)))
done
