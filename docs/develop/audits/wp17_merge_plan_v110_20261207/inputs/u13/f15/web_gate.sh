#!/usr/bin/env bash
# U13 F14 (L68 pipeline replay) + F15 (R32 full web jest red set) on the deploy tree, after U3 b/b6.sh:
# an archive copy of tree T (web + internal + docs) with node_modules = the deps-e0aeecf4 symlink.
set -u
export LC_ALL=C
T=ffdf1d59b
WT=/home/jo/rf/ragflow_go-wp17
U=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs
K=$U/u3/web_known_red_tag_v110.txt
NM=/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules
W=/home/jo/rf/ragflow-go-lab/build-wp17/u13-work/web
R14=$U/u13/f14/res; R15=$U/u13/f15/res
mkdir -p $R14 $R15
echo "F14/F15 $(date -Is) T=$(git -C $WT rev-parse $T)"
echo "lockfile md5 at T: $(git -C $WT cat-file -p $T:web/package-lock.json | md5sum | cut -c1-32); install: $(md5sum < $NM/../package-lock.json | cut -c1-32)"
rm -rf $W; mkdir -p $W/src
git -C $WT archive $T web internal docs | tar -x -C $W/src
ln -s $NM $W/src/web/node_modules
# F14: L68
# The rc192 original refuses ./remark-display-math since RC-226; the rc226 copy inlines it (F14 row).
node /home/jo/rf/ragflow_go/docs/develop/audits/rc226_display_math_20261119/pipeline_replay.mjs $W/src $NM > $R14/pipeline_replay_rc226.txt 2>&1
echo "F14 replay rc=$?"; grep -E 'XSS_SURVIVORS|CODE_TEXT_LOST' $R14/pipeline_replay_rc226.txt
# F15: R32
cd $W/src/web
npx jest --ci --json --outputFile=$W/jest.json > $W/jest.log 2>&1; echo "jest rc=$?"
python3 -B - "$W/jest.json" "$W/src/web" > $R15/red.txt <<'PY'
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
sort -u -o $R15/red.txt $R15/red.txt
python3 -B -c "import json;d=json.load(open('$W/jest.json'));print('jest suites failed',d['numFailedTestSuites'],'of',d['numTotalTestSuites'],'tests failed',d['numFailedTests'],'passed',d['numPassedTests'],'total',d['numTotalTests'])" | tee $R15/jest_summary.txt
sort -u $K > $W/known.sorted
echo "red lines $(wc -l < $R15/red.txt); known $(wc -l < $W/known.sorted)" | tee -a $R15/jest_summary.txt
comm -23 $R15/red.txt $W/known.sorted > $R15/red_extra.txt; comm -13 $R15/red.txt $W/known.sorted > $R15/known_now_green.txt
echo "red_extra=$(wc -l < $R15/red_extra.txt) known_now_green=$(wc -l < $R15/known_now_green.txt)" | tee -a $R15/jest_summary.txt
grep -E '^(Tests|Test Suites):' $W/jest.log | tee -a $R15/jest_summary.txt
