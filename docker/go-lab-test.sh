#!/usr/bin/env bash
# Run `build.sh --test` for the given packages (and go test flags) in the offline builder (README.go-lab-build.md),
# with WORDNET_DIR set so the WordNet-backed tests (the shared synonym golden) run instead of skipping.
# BUILDER_EXTRA adds docker arguments (the mutation checks overlay a mutated file read-only).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
B=${GO_LAB_BUILD:-/home/jo/rf/ragflow-go-lab/build}
# LAB_RUNTIME_VISION names another tree's .runtime/vision (a git worktree has none).
WN_ZIP=${LAB_RUNTIME_VISION:-$REPO/.runtime/vision}/nltk-data/corpora/wordnet.zip
WN=$B/wordnet
if [ ! -f "$WN/wordnet/index.noun" ]; then
  [ -f "$WN_ZIP" ] || { echo "go-lab-test: $WN_ZIP missing (the lab NLTK data)" >&2; exit 2; }
  [ ! -e "$WN" ] || { echo "go-lab-test: $WN exists without wordnet/index.noun; remove it" >&2; exit 2; }
  rm -rf "${WN:?}.staging" && mkdir -p "$WN.staging" && unzip -q -o "$WN_ZIP" -d "$WN.staging" && mv "$WN.staging" "$WN"
fi
# GO_LAB_TEST_NETWORK names an internal docker network for the run (the lab
# MySQL integration runner, go-lab-mysql-it.sh); without it there is none.
NET=${GO_LAB_TEST_NETWORK:-none}
if [ "$NET" != none ] && [ "$(docker network inspect -f '{{.Internal}}' "$NET")" != true ]; then
  echo "go-lab-test: refused: $NET is not an internal network" >&2; exit 2
fi
exec docker run --rm --network "$NET" --read-only --user 1000:1000 \
  --cap-drop ALL --security-opt no-new-privileges \
  --cpus 8 --cpuset-cpus 0-7 --memory 12g --memory-swap 12g --pids-limit 256 \
  --mount type=bind,src="$REPO",dst=/src,readonly \
  --mount type=bind,src="$B/go-mod",dst=/build/go-mod \
  --mount type=bind,src="$B/go-cache",dst=/build/go-cache \
  --mount type=bind,src="$B/script-cache",dst=/src/.cache \
  --mount type=bind,src="$B/cpp",dst=/src/internal/binding/cpp/cmake-build-release \
  --mount type=bind,src="$B/bin",dst=/src/bin \
  --mount type=bind,src="$B/deps/cl100k_base.tiktoken",dst=/src/deps/cl100k_base.tiktoken,readonly \
  --mount type=bind,src="$B/native",dst=/home/alice/ragflow-native-libs \
  --mount type=bind,src="$B/tmp",dst=/build/tmp \
  --mount type=bind,src="$WN/wordnet",dst=/build/wordnet,readonly \
  -e GOMODCACHE=/build/go-mod -e GOCACHE=/build/go-cache -e TMPDIR=/build/tmp \
  -e 'GOFLAGS=-p=8 -buildvcs=false' -e GOMAXPROCS=8 -e GOPROXY=off -e GOTOOLCHAIN=local \
  -e MODEL_DIR=/opt/ragflow-deepdoc-models -e DEEPDOC_MODEL_DIR=/opt/ragflow-deepdoc-models \
  -e WORDNET_DIR=/build/wordnet \
  ${BUILDER_EXTRA:-} -w /src ragflow-go-lab-builder:local /bin/bash -c 'bash build.sh --test "$@"' _ "$@"
