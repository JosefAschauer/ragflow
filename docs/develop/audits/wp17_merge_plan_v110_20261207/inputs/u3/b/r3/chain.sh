#!/usr/bin/env bash
# Phase B round 3 on T4 (freeze 3): B1, B5, B2, B7, B3, B4 in sequence (the build/test units share the flock).
set -u
export T=4578af07d64c7c17c610e2e4dc94dcfe2bb32252
E=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end; R=$E/r3
RUN=$E/wp17run.sh; BIN=/home/jo/rf/ragflow-go-lab/build-wp17/bin/ragflow_server
bc() { bash $R/bcheck.sh "$1"; }

{ bc B1-start
  bash $RUN build --go > $R/b1.build.log 2>&1; echo "build rc=$?"
  echo "built-successfully lines: $(grep -c 'built successfully' $R/b1.build.log)"
  echo "--- readelf -p .comment (dwo warnings dropped)"; readelf -p .comment $BIN 2>/dev/null | grep -v -i dwo
  sha256sum $BIN
  bc B1-end; } > $R/b1.log 2>&1

{ bc B5-start; bash $R/b5.sh
  echo "B5 addendum (standalone commands):"
  for c in "fork-abstain export" "repair-linked-files"; do
    set -- $c; n=sa-$1
    timeout 60 docker run --rm --network none --read-only --mount type=bind,src=$(dirname $BIN),dst=/b,readonly --entrypoint /b/ragflow_server ragflow-go-lab-app:local --"$@" --help > $R/b5/out/$n.out 2>&1
    printf '%-22s rc=%-3s usage=%s panic=%s unknown=%s\n' "$n" "$?" "$(grep -ci usage $R/b5/out/$n.out)" "$(grep -cE 'panic|SIGSEGV|fatal error' $R/b5/out/$n.out)" "$(grep -ci unknown $R/b5/out/$n.out)"
  done
  bc B5-end; } > $R/b5.log 2>&1

{ bc B2-start
  bash $RUN test ./... -v > $R/b2.test.log 2>&1; echo "test rc=$?"
  echo "ok lines: $(grep -cE '^ok ' $R/b2.test.log)"
  echo "FAIL/build-failed/panic lines: $(grep -cE '^(FAIL|--- FAIL)|\[build failed\]|^panic:' $R/b2.test.log)"
  bc B2-end; } > $R/b2.log 2>&1

{ bc B7-start
  bash $RUN test -tags cgo,static,integration -c -o /build/tmp/doc_it.test ./internal/service/document > $R/b7/compile.log 2>&1; echo "compile rc=$?"
  echo "tree at compile $(git -C /home/jo/rf/ragflow_go-wp17 write-tree)"
  bash $R/b7/run.sh real > $R/b7/real.log 2>&1; echo "run rc=$?"
  grep -E '^(=== RUN|--- (PASS|FAIL|SKIP))' $R/b7/real.log | grep -v '/'
  git -C /home/jo/rf/ragflow_go-wp17 diff --quiet 90b2358544c7 $T -- vision_sidecar internal/service/document/fork_document_update_integration_test.go; echo "validator/test unchanged since A4 tree (rc 0 = mutant not repeated): rc=$?"
  bc B7-end; } > $R/b7.log 2>&1

{ bc B3-start
  for f in --test-integration-go --test-manual --test-e2e; do
    n=${f#--test-}; bash $RUN build $f ./... -run '^$' -exec /bin/true > $R/b3/$n.log 2>&1; rc=$?
    echo "$f rc=$rc FAIL/build-failed lines=$(grep -cE '^(FAIL|--- FAIL)|\[build failed\]' $R/b3/$n.log) ok-lines=$(grep -cE '^ok ' $R/b3/$n.log)"
  done
  bc B3-end; } > $R/b3.log 2>&1

{ bc B4-start
  python3 -B $R/pkglist.py $T > $R/b4/pkgs.txt 2> $R/b4/dropped.txt
  echo "packages $(wc -l < $R/b4/pkgs.txt)"
  diff $E/b4/pkgs.txt $R/b4/pkgs.txt > /dev/null && echo "package list == round 2" || { echo "package list DIFFERS from round 2:"; diff $E/b4/pkgs.txt $R/b4/pkgs.txt; }
  bash $R/preflight.sh || { echo "preflight FAIL: B4 not run"; bc B4-end; exit 0; }
  timeout 3600 bash $RUN mysql -v $(cat $R/b4/pkgs.txt) > $R/b4/mysql.log 2>&1; echo "mysql rc=$?"
  grep -E 'lab mysql:|cleanup' $R/b4/mysql.log | tail -3
  echo "cleanup FAILED lines: $(grep -c 'cleanup FAILED' $R/b4/mysql.log)"
  miss=0; while read -r p; do q=ragflow/${p#./}; grep -qE "^(ok|FAIL|\?)[[:space:]]+$q([[:space:]]|$)" $R/b4/mysql.log || { echo "NO RESULT LINE $p"; miss=$((miss+1)); }; done < $R/b4/pkgs.txt
  echo "packages without a result line: $miss"
  echo "ok $(grep -cE '^ok ' $R/b4/mysql.log) FAIL $(grep -cE '^FAIL[[:space:]]+ragflow/' $R/b4/mysql.log)"
  python3 -B $R/classify.py $R/b4/mysql.log > $R/b4/red_skip.tsv
  awk -F'\t' '$1=="FAIL"{print $4}' $R/b4/red_skip.tsv | sort | uniq -c
  bc B4-end; } > $R/b4.log 2>&1
echo "chain done $(date -Is)" > $R/chain.done
