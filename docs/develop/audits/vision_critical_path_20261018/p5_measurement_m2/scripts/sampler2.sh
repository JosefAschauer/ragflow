#!/usr/bin/env bash
# sampler.sh OUTDIR MAXSECONDS — ingestor memory.current every 1 s (host cgroup; kernel 5.15 has no memory.peak), and every 5 s:
# cpu.stat, oom_kill, /tmp use, sidecar children, GPU (host nvidia-smi). Stops at OUTDIR/stop or MAXSECONDS.
O=$1; END=$(( $(date +%s) + $2 )); C=ragflow-go-app-ingestor-1
CG=/sys/fs/cgroup/system.slice/docker-$(docker inspect -f '{{.Id}}' $C).scope
echo -e "ts\tmem_max_5s\tmem_cur\tshmem\tcpu_usec\toom_kill\ttmp_used_kb\tdocling_dirs\tchildren_canonical\tchildren_index\tchildren_other\tgpu_used_mib\tgpu_util\tingestor_gpu_mib\tingestor_gpu_pids\tgpu_used_max_5s" > $O/samples.tsv
while [ ! -e $O/stop ] && [ "$(date +%s)" -lt $END ]; do
  mx=0; gx=0; for i in 1 2 3 4 5; do v=$(cat $CG/memory.current); [ "$v" -gt "$mx" ] && mx=$v; q=$(timeout 5 nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1 | tr -d " "); [ -n "$q" ] && [ "$q" -gt "$gx" ] && gx=$q; sleep 1; done
  ts=$(date -u +%FT%TZ); cur=$(cat $CG/memory.current); sh=$(awk '$1=="shmem"{print $2}' $CG/memory.stat)
  cpu=$(awk '$1=="usage_usec"{print $2}' $CG/cpu.stat); oom=$(awk '$1=="oom_kill"{print $2}' $CG/memory.events)
  tmp=$(timeout 10 docker exec $C sh -c 'echo $(df -k /tmp | tail -1 | awk "{print \$3}") $(ls /tmp/docling 2>/dev/null | wc -l)')
  top=$(timeout 10 docker top $C -eo pid,args 2>/dev/null | tail -n +2)
  pids=$(echo "$top" | awk '{print $1}' | tr '\n' ' ')
  nc=$(echo "$top" | grep python | grep -c 'canonical'); ni=$(echo "$top" | grep python | grep -v canonical | grep -c 'index'); no=$(echo "$top" | grep -c 'python'); no=$((no-nc-ni))
  g=$(timeout 10 nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader,nounits | head -1 | tr -d ' ' | tr ',' '\t')
  apps=$(timeout 10 nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits | tr -d ' ')
  gm=0; gp=""
  for a in $apps; do p=${a%,*}; m=${a#*,}; case " $pids " in *" $p "*) gm=$((gm+m)); gp="$gp$p:$m,";; esac; done
  echo -e "$ts\t$mx\t$cur\t$sh\t$cpu\t$oom\t$(echo $tmp | tr ' ' '\t')\t$nc\t$ni\t$no\t$g\t$gm\t${gp:--}\t$gx" >> $O/samples.tsv
  { echo "# $ts"; echo "$top" | grep python | cut -c1-220; } >> $O/top.txt
done
