#!/usr/bin/env bash
# start_samplers.sh OUTDIR MAXSECONDS — the 200 ms memory sampler, the 1 s GPU and /tmp samplers.
O=$1; MAX=$2; M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/u2m; mkdir -p $O
C=ragflow-go-app-ingestor-1; CG=/sys/fs/cgroup/system.slice/docker-$(docker inspect -f '{{.Id}}' $C).scope
nohup timeout $((MAX+60)) python3 -I -B $M/sampler200.py $CG $O $MAX > $O/sampler200.err 2>&1 &
nohup timeout $((MAX+60)) $M/gpu1s.sh $O $MAX > $O/gpu1s.err 2>&1 &
nohup timeout $((MAX+60)) $M/tmp1s.sh $O $MAX > $O/tmp1s.err 2>&1 &
echo "$(date -u +%FT%TZ) samplers started (200 ms memory, 1 s GPU, 1 s /tmp), max $MAX s" >> $O/timeline.txt
