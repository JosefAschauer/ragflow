#!/usr/bin/env bash
# start_samplers.sh OUTDIR CGROUP_DIR MAXSECONDS — the 200 ms memory sampler, the 1 s GPU and /tmp samplers (M's, unchanged).
# Writes their pids to OUTDIR/sampler_pids. They stop at OUTDIR/stop or MAXSECONDS.
O=$1; CG=$2; MAX=$3; S=$(dirname "$(readlink -f "$0")"); mkdir -p $O
nohup timeout $((MAX+60)) python3 -I -B $S/sampler200.py $CG $O $MAX > $O/sampler200.err 2>&1 &
echo $! > $O/sampler_pids
nohup timeout $((MAX+60)) bash $S/gpu1s.sh $O $MAX > $O/gpu1s.err 2>&1 &
echo $! >> $O/sampler_pids
nohup timeout $((MAX+60)) bash $S/tmp1s.sh $O $MAX > $O/tmp1s.err 2>&1 &
echo $! >> $O/sampler_pids
echo "$(date -u +%FT%TZ) samplers started (200 ms memory, 1 s GPU, 1 s /tmp), max $MAX s, pids $(tr '\n' ' ' < $O/sampler_pids)" >> $O/timeline.txt
