#!/usr/bin/env bash
# Phase B round 2 on T2: lock-holding units in sequence. Do not edit while running.
E=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end; cd $E
BIN=/home/jo/rf/ragflow-go-lab/build-wp17/bin/ragflow_server
# B1
{ ./bcheck.sh B1-start; timeout 3000 ./wp17run.sh build --go > b1.build.log 2>&1; echo "build rc=$?"; grep -c 'built successfully' b1.build.log | xargs echo "built-successfully lines:"; echo "--- readelf -p .comment (dwo warnings dropped)"; readelf -p .comment $BIN 2>/dev/null | grep -E 'Linker|clang|GCC'; echo "sha256 $(sha256sum $BIN)"; ./bcheck.sh B1-end; } > b1.log 2>&1
# B5
{ ./bcheck.sh B5-start; ./b5/b5.sh; ./bcheck.sh B5-end; } > b5.log 2>&1
# B2
{ ./bcheck.sh B2-start; timeout 5400 ./wp17run.sh test ./... -v > b2.test.log 2>&1; echo "test rc=$?"; ./bcheck.sh B2-end; } > b2.log 2>&1
# B7
mkdir -p b7
{ ./bcheck.sh B7-start; timeout 1800 ./wp17run.sh test -tags cgo,static,integration -c -o /build/tmp/doc_it.test ./internal/service/document > b7/compile.log 2>&1; echo "compile rc=$?"; echo "tree at compile $(git -C /home/jo/rf/ragflow_go-wp17 write-tree)"; bash a4/run.sh real > b7/real.log 2>&1; echo "run rc=$?"; grep -E '^(=== RUN|--- (PASS|FAIL|SKIP))' b7/real.log; ./bcheck.sh B7-end; } > b7.log 2>&1
# B3
mkdir -p b3
{ ./bcheck.sh B3-start; for f in --test-integration-go --test-manual --test-e2e; do n=${f#--test-}; timeout 2700 ./wp17run.sh build $f ./... -run '^$' -exec /bin/true > b3/$n.log 2>&1; rc=$?; bad=$(grep -c -E '^(FAIL|--- FAIL)|\[build failed\]|\[setup failed\]' b3/$n.log); echo "$f rc=$rc FAIL/build-failed lines=$bad ok-lines=$(grep -c -E '^ok ' b3/$n.log)"; done; ./bcheck.sh B3-end; } > b3.log 2>&1
# B4
{ ./bcheck.sh B4-start; python3 -B b4/pkglist.py 01ed56d39b7334e0af01766ef542df646d8234e2 > b4/pkgs.txt 2> b4/dropped.txt; echo "packages $(wc -l < b4/pkgs.txt)"; cmp b4/pkgs.txt r1/b4/pkgs.txt && echo "package list == r1"; BUILDER_EXTRA= ./b4/preflight.sh || exit 1; timeout 3600 ./wp17run.sh mysql -v $(cat b4/pkgs.txt) > b4/mysql.log 2>&1; echo "mysql rc=$?"; grep -E 'lab mysql: (removed|cleanup)' b4/mysql.log; python3 -B b4/classify.py b4/mysql.log > b4/red_skip.tsv; echo "ok=$(grep -cE '^ok ' b4/mysql.log) FAIL-pkg=$(grep -cE '^FAIL\s' b4/mysql.log)"; awk -F'\t' '$1=="FAIL"{print $4}' b4/red_skip.tsv | sort | uniq -c; ./bcheck.sh B4-end; } > b4.log 2>&1
echo "r2 lock chain done $(date -Is)"
