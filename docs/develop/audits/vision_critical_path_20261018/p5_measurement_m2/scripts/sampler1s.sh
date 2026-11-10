#!/usr/bin/env bash
# sampler1s.sh OUTDIR MAXSECONDS — every 1 s: GPU memory.used (host nvidia-smi), ingestor memory.current, and the
# ingestor's sidecar children read from the host cgroup's cgroup.procs + /proc/PID/cmdline (canonical and index mode
# share the command line /sidecar/canonical.py, so children_gpu counts both; other = every other python process).
# Stops at OUTDIR/stop or MAXSECONDS.
O=$1; END=$(( $(date +%s) + $2 )); C=ragflow-go-app-ingestor-1
CG=/sys/fs/cgroup/system.slice/docker-$(docker inspect -f '{{.Id}}' $C).scope
echo -e "ts\tepoch_ms\tgpu_used_mib\tmem_cur\tchildren_gpu\tchildren_other\tgpu_child_pids" > $O/samples1s.tsv
while [ ! -e $O/stop ] && [ "$(date +%s)" -lt $END ]; do
  t0=$(date +%s%N)
  g=$(timeout 3 nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1 | tr -d ' ')
  mem=$(cat $CG/memory.current); n=0; o=0; pl=""
  for p in $(cat $CG/cgroup.procs); do
    cl=$(tr '\0' ' ' < /proc/$p/cmdline 2>/dev/null) || continue
    case "$cl" in *"/sidecar/canonical.py"*) n=$((n+1)); pl="$pl$p,";; *python*) o=$((o+1));; esac
  done
  echo -e "$(date -u +%FT%TZ)\t$((t0/1000000))\t${g:-}\t$mem\t$n\t$o\t${pl:--}" >> $O/samples1s.tsv
  el=$(( ($(date +%s%N) - t0) / 1000000 )); [ $el -lt 1000 ] && sleep $(printf '0.%03d' $((1000-el)))
done
