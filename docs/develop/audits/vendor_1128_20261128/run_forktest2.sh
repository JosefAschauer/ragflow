#!/usr/bin/env bash
# Round 2: plain set without test_sse_response_timeout.py (KeyError 'hosts' at collection, both trees); that file alone with --lab-services.
set -u
D=$(cd "$(dirname "$0")" && pwd); export LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision
for side in after before; do
  root=/home/jo/rf/ragflow_go-vendor1128; [ $side = before ] && root=/home/jo/rf/ragflow_go
  cd $root
  files=$(for f in $(cat $D/tests_plain3.txt); do [ -f vision_sidecar/vendor/$f ] && echo $f; done)
  timeout 5400 vision_sidecar/harness/forktest.sh vision_sidecar $files > $D/forktest_$side.txt 2>&1; echo "rc=$?" >> $D/forktest_$side.txt
  f=test/unit_test/api/test_sse_response_timeout.py
  out=$(timeout 1200 vision_sidecar/harness/forktest.sh --lab-services vision_sidecar $f 2>&1); rc=$?
  echo "$f rc=$rc $(echo "$out" | grep -E '[0-9]+ (passed|failed|error)' | tail -1)" >> $D/forktest_labsvc_$side.txt
done
