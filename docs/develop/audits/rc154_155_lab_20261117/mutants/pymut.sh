#!/usr/bin/env bash
# pymut.sh <name> <sidecar-relative file> <spec name> <unittest target>...
# Unit 4 Python mutant runner: stages a copy of the repository's vision_sidecar (and the forkindex testdata beside
# it), applies specs/<spec>.old -> specs/<spec>.new (first occurrence; a vendored file's digest is re-recorded in the
# staged manifest so the run fails on the pin, not on byte drift), runs the targets in the lab image (pyrun.sh) and
# reports KILLED when they fail. MUT_WORK the work directory (default ${TMPDIR:-/tmp}/u4mut).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../../.." && pwd)
WORK=${MUT_WORK:-${TMPDIR:-/tmp}/u4mut}
name=$1 file=$2 spec=$3; shift 3
stage="$WORK/pystage/$name"
rm -rf "$stage" && mkdir -p "$stage/internal/ingestion/forkindex"
cp -a "$REPO/vision_sidecar" "$stage/vision_sidecar"
cp -a "$REPO/internal/ingestion/forkindex/testdata" "$stage/internal/ingestion/forkindex/testdata"
python3 -B - "$stage/vision_sidecar/$file" "$HERE/specs/$spec.old" "$HERE/specs/$spec.new" <<'EOF'
import sys
path, old, new = sys.argv[1:]
text, o, n = open(path).read(), open(old).read(), open(new).read()
if o not in text:
    sys.exit("mutant text not found")
open(path, "w").write(text.replace(o, n, 1))
EOF
[ $? = 0 ] || { echo "$name: MUTANT NOT APPLIED"; exit 2; }
case "$file" in vendor/*)
  python3 -B - "$stage/vision_sidecar" "${file#vendor/}" <<'EOF'
import hashlib, json, sys
root, name = sys.argv[1:]
path = root + "/manifest.json"
manifest = json.load(open(path))
blob = open(root + "/vendor/" + name, "rb").read()
manifest["files"][name].update(sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob))
open(path, "w").write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
EOF
  ;;
esac
"$HERE/pyrun.sh" -s "$stage/vision_sidecar" "$@" > "$WORK/pystage/$name.log" 2>&1
rc=$?
if [ $rc != 0 ] && grep -qE "^(FAILED|ERROR)" "$WORK/pystage/$name.log"; then echo "$name: KILLED"; grep -m3 -E "^(FAIL|ERROR):" "$WORK/pystage/$name.log"
elif [ $rc = 0 ]; then echo "$name: SURVIVED"; else echo "$name: ERROR rc=$rc"; tail -5 "$WORK/pystage/$name.log"; fi
rm -rf "$stage"
