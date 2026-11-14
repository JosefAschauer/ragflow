#!/usr/bin/env bash
# The §4.2 test run of a per-file vendor update (vendor_per_file_commit_design.md): the vendored fork's
# pytest modules, named files only, in the lab image, on a writable scratch copy of the vendor tree.
#
#   forktest.sh <sidecar dir> <vendor-relative test file>...
#     <sidecar dir>  a vision_sidecar checkout (mounted read-only at /sidecar; its vendor/ is copied to /tmp/v)
#     test files     the `tests_required` list of the update's output, e.g. test/unit_test/rag/utils/test_x.py
#
# Environment: LAB_RUNTIME (default <repo of the sidecar>/.runtime/vision; a worktree has none, set it to the
# main checkout's), LAB_IMAGE (default ragflow-go-lab-app:local). No network, no lab service: the fork's
# config points at an unreachable MySQL. Prints per file `collected N` and then pytest's run; exits non-zero
# when a file collects nothing or does not exist, on a collection error, or when any test fails.
set -euo pipefail
sidecar=$(readlink -f "${1:?sidecar dir}")
shift
[ "$#" -gt 0 ] || { echo "usage: forktest.sh <sidecar dir> <vendor-relative test file>..." >&2; exit 2; }
for name in "$@"; do
  [ -f "$sidecar/vendor/$name" ] || { echo "refused: $name is not a vendored file (named files only, never a directory)" >&2; exit 2; }
done
runtime=${LAB_RUNTIME:-$(dirname "$sidecar")/.runtime/vision}
[ -d "$runtime/python" ] || { echo "refused: no lab runtime at $runtime (set LAB_RUNTIME)" >&2; exit 2; }

docker run --rm --network none --user 0:1000 \
  -v "$sidecar:/sidecar:ro" \
  -v "$runtime/python:/lab-python:ro" \
  -v "$runtime/site-packages:/lab-python/lib/python3.13/site-packages:ro" \
  -v "$runtime/assets:/lab-assets:ro" \
  -v "$runtime/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro" \
  -v "$runtime/rag-res:/lab-assets/rag/res:ro" \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:exec -w /tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -e HOME=/tmp -e RAG_PROJECT_BASE=/lab-assets -e NLTK_DATA=/lab-assets/ragflow_deps/nltk_data \
  --entrypoint /bin/sh "${LAB_IMAGE:-ragflow-go-lab-app:local}" -c '
set -e
cp -r /sidecar/vendor /tmp/v
printf "mysql:\n  name: isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: \"\"\nredis: {}\n" > /tmp/sc.yaml
cd /tmp/v
export RAGFLOW_CONFIG=/tmp/sc.yaml
pytest="/lab-python/bin/python -B -m pytest -p no:cacheprovider --color=no"
# node ids, one per line: the fork'"'"'s addopts carry -v, which would turn -q into the tree listing
$pytest --collect-only -o addopts= -q "$@" > /tmp/collected.txt || { cat /tmp/collected.txt; echo "collection failed"; exit 4; }
empty=0
for name in "$@"; do
  n=$(grep -c "^$name::" /tmp/collected.txt || true)
  echo "collected $n $name"
  [ "$n" -gt 0 ] || empty=1
done
[ "$empty" = 0 ] || { echo "a named file collected nothing"; exit 4; }
$pytest -q -rfE "$@"
' sh "$@"
