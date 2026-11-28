#!/usr/bin/env bash
# Forktest of unit A+B tests_required: plain set in one run, the lab-services set one file per run (RC-142); after = worktree, before = main checkout.
set -u
D=$(cd "$(dirname "$0")" && pwd); export LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision
for side in after before; do
  root=/home/jo/rf/ragflow_go-vendor1128; [ $side = before ] && root=/home/jo/rf/ragflow_go
  cd $root
  files=$(for f in $(cat $D/tests_plain2.txt); do [ -f vision_sidecar/vendor/$f ] && echo $f; done)
  timeout 5400 vision_sidecar/harness/forktest.sh vision_sidecar $files > $D/forktest_$side.txt 2>&1; echo "rc=$?" >> $D/forktest_$side.txt
  : > $D/forktest_labsvc_$side.txt
  for f in $(cat $D/tests_labsvc.txt); do
    [ -f vision_sidecar/vendor/$f ] || { echo "ABSENT $f" >> $D/forktest_labsvc_$side.txt; continue; }
    out=$(timeout 1200 vision_sidecar/harness/forktest.sh --lab-services vision_sidecar $f 2>&1); rc=$?
    echo "$f rc=$rc $(echo "$out" | grep -E '[0-9]+ (passed|failed|error)' | tail -1)" >> $D/forktest_labsvc_$side.txt
    echo "$out" > $D/labsvc_${side}_$(basename $f .py).txt
  done
done
