#!/usr/bin/env bash
# B5: help / compose cells for B1's binary in ragflow-go-lab-app:local. Never without --help.
E=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/r3
BIN=/home/jo/rf/ragflow-go-lab/build-wp17/bin
CONF=/home/jo/rf/config_go/service_conf.go-lab.yaml
O=$E/b5/out; mkdir -p $O
run() { # name, extra-mount(0/1), args...
  local name=$1 conf=$2; shift 2
  local m=(--mount type=bind,src=$BIN,dst=/b,readonly)
  [ "$conf" = 1 ] && m+=(--mount type=bind,src=$CONF,dst=/ragflow-go/lab-conf/service_conf.yaml,readonly)
  timeout 60 docker run --rm --network none --read-only "${m[@]}" --entrypoint /b/ragflow_server ragflow-go-lab-app:local "$@" > $O/$name.out 2>&1
  local rc=$?
  local usage=$(grep -c -i 'usage' $O/$name.out); local panic=$(grep -c -E 'panic|SIGSEGV|fatal error' $O/$name.out)
  local unk=$(grep -c -i 'unknown' $O/$name.out)
  printf '%-22s rc=%-3s usage=%s panic=%s unknown=%s args=%s\n' "$name" "$rc" "$usage" "$panic" "$unk" "$*"
}
echo "B5 $(date -Is) bin sha256 $(sha256sum $BIN/ragflow_server | cut -c1-64)"
echo "control (expected help exit code taken from this call):"
run control 0 --help
for m in api admin ingestor syncer chatter migrate; do run mode-$m 0 --$m --help; done
run standalone 0 --help
for m in api ingestor admin; do run compose-$m 1 --$m -f /ragflow-go/lab-conf/service_conf.yaml --help; done
echo "negative control (must be non-zero with an unknown-flag error):"
run neg-api 1 --api -f /ragflow-go/lab-conf/service_conf.yaml --help --bogus-flag
