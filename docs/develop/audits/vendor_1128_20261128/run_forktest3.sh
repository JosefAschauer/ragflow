#!/usr/bin/env bash
# Round 3 over the A+B+lease-chain union: a collection pass moves every file that fails to collect (KeyError 'hosts',
# RC-142) to the --lab-services one-by-one set; then the plain set in one run; after = worktree, before = main checkout.
set -u
D=$(cd "$(dirname "$0")" && pwd); export LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision
cd /home/jo/rf/ragflow_go-vendor1128
grep -v '^test/unit_test/api/apps/' $D/tests_union.txt > $D/r3_plain.txt; grep '^test/unit_test/api/apps/' $D/tests_union.txt > $D/r3_labsvc.txt
for i in 1 2 3 4 5 6; do
  out=$(timeout 1800 vision_sidecar/harness/forktest.sh vision_sidecar $(cat $D/r3_plain.txt) 2>&1); rc=$?
  bad=$(echo "$out" | grep -E '^ERROR test/' | sed 's/^ERROR \([^ ]*\).*/\1/' | sort -u)
  [ -z "$bad" ] && { echo "$out" > $D/forktest_after.txt; echo "rc=$rc" >> $D/forktest_after.txt; break; }
  echo "$bad" >> $D/r3_labsvc.txt; grep -vxFf <(echo "$bad") $D/r3_plain.txt > $D/r3_plain.tmp; mv $D/r3_plain.tmp $D/r3_plain.txt
done
for side in after before; do
  root=/home/jo/rf/ragflow_go-vendor1128; [ $side = before ] && root=/home/jo/rf/ragflow_go
  cd $root
  if [ $side = before ]; then
    files=$(for f in $(cat $D/r3_plain.txt); do [ -f vision_sidecar/vendor/$f ] && echo $f; done)
    timeout 5400 vision_sidecar/harness/forktest.sh vision_sidecar $files > $D/forktest_before.txt 2>&1; echo "rc=$?" >> $D/forktest_before.txt
  fi
  : > $D/forktest_labsvc_$side.txt
  for f in $(sort -u $D/r3_labsvc.txt); do
    [ -f vision_sidecar/vendor/$f ] || { echo "ABSENT $f" >> $D/forktest_labsvc_$side.txt; continue; }
    out=$(timeout 1200 vision_sidecar/harness/forktest.sh --lab-services vision_sidecar $f 2>&1); rc=$?
    echo "$f rc=$rc $(echo "$out" | grep -E '[0-9]+ (passed|failed|error)' | tail -1)" >> $D/forktest_labsvc_$side.txt
  done
done
