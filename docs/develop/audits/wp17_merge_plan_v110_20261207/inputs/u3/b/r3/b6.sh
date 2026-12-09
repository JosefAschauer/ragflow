#!/usr/bin/env bash
# B6: web gates on an archive copy of tree T (web + internal + docs); node_modules = deps-e0aeecf4 symlink.
set -u
export LC_ALL=C
T=4578af07d64c7c17c610e2e4dc94dcfe2bb32252
WT=/home/jo/rf/ragflow_go-wp17
E=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/end/r3; B=$E/b6
K=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/web_known_red_tag_v110.txt
C=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/lead/control
NM=/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules
echo "B6 $(date -Is) T=$T"
echo "lockfile md5 at T: $(git -C $WT cat-file -p $T:web/package-lock.json | md5sum | cut -c1-32)"
rm -rf $B/src; mkdir -p $B/src
git -C $WT archive $T web internal docs | tar -x -C $B/src
echo $T > $B/tree.txt
ln -s $NM $B/src/web/node_modules
cd $B/src/web
# 4b jest
npx jest --ci --json --outputFile=$B/jest.json > $B/jest.log 2>&1; echo "jest rc=$?"
python3 -B - "$B/jest.json" "$B/src/web" > $B/red.txt <<'PY'
import json,sys,os
d=json.load(open(sys.argv[1])); root=sys.argv[2]
out=set()
for s in d["testResults"]:
    f=os.path.relpath(s["name"], root)
    for a in s["assertionResults"]:
        if a["status"]=="failed": out.add(" › ".join([f,*a["ancestorTitles"],a["title"]]))
    if s.get("status")=="failed" and not any(a["status"]=="failed" for a in s["assertionResults"]):
        out.add(f+" › <suite failed to run>")
print("\n".join(sorted(out)))
PY
sort -u -o $B/red.txt $B/red.txt
python3 -B -c "import json;d=json.load(open('$B/jest.json'));print('jest suites failed',d['numFailedTestSuites'],'tests failed',d['numFailedTests'],'passed',d['numPassedTests'],'total',d['numTotalTests'])"
sort -u $K > $B/known.sorted
echo "red lines $(wc -l < $B/red.txt); known $(wc -l < $B/known.sorted)"
comm -23 $B/red.txt $B/known.sorted > $B/red_extra.txt; comm -13 $B/red.txt $B/known.sorted > $B/known_now_green.txt
echo "red_extra=$(wc -l < $B/red_extra.txt) known_now_green=$(wc -l < $B/known_now_green.txt)"
# 4c tsc set gate
npx tsc --noEmit -p . > $B/tsc.log 2>&1; echo "tsc rc=$?"
grep -E '^src/.*\([0-9]+,[0-9]+\): error' $B/tsc.log | sed -E 's/\([0-9]+,[0-9]+\): error/: error/' | sort -u > $B/tsc.norm
sort -u $C/tsc_head.norm $C/tsc_tag.norm > $B/tsc_base.norm
comm -23 $B/tsc.norm $B/tsc_base.norm > $B/tsc_new.txt
echo "tsc error lines $(grep -cE '^src/.*: error' $B/tsc.log); new vs HEAD∪tag: $(wc -l < $B/tsc_new.txt)"
diff <(sort -u /home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/c46d/tsc_new.txt) $B/tsc_new.txt > /dev/null && echo "tsc_new == Q-4 set (l7/c46d/tsc_new.txt)" || echo "tsc_new DIFFERS from Q-4 set"
# 16 vite build (bundle copy = this dir)
npx vite build > $B/vite_build.log 2>&1; echo "vite rc=$?"
ls dist/chunk/js 2>/dev/null | wc -l | xargs echo "dist js files:"
grep -l 'http_api_reference' dist/chunk/js/*.js 2>/dev/null | head -1 | xargs -r echo "raw api reference bundled in:"
# 4a / 4d (A5's two commands; scope from T)
git -C $WT diff --name-only --diff-filter=AMR --relative=web/ 72032afa8 $T -- web/src | grep -E '\.(ts|tsx)$' > $B/oxfmt_scope.txt
echo "oxfmt scope $(wc -l < $B/oxfmt_scope.txt)"
npx oxfmt --check $(cat $B/oxfmt_scope.txt) > $B/oxfmt.log 2>&1; echo "oxfmt rc=$?"
grep -E '^src/' $B/oxfmt.log | sed 's/ (.*//' | tee $B/oxfmt_unformatted.txt
npx oxlint src > $B/oxlint.log 2>&1; echo "oxlint rc=$?"
