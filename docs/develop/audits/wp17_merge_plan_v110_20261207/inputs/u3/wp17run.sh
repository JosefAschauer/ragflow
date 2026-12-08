#!/usr/bin/env bash
# U3 build/test runner for the v1.1.0 merge worktree: the go-lab builder image with the
# build-wp17 root (office_oxide 0.1.17, pdf_oxide 0.3.78) and the cached Go 1.27.4
# toolchain on PATH (the image ships 1.27.1; go.mod needs 1.27.4).
#   wp17run.sh build <build.sh args...>   e.g. build --go
#   wp17run.sh test  <go-lab-test.sh args...>
#   wp17run.sh mysql <go-lab-mysql-it.sh args...>
set -euo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-wp17}
export GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-wp17
export LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision
TC=/build/go-mod/golang.org/toolchain@v0.0.1-go1.27.4.linux-amd64
IMG_PATH=/home/alice/.local/bin:/usr/local/go/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
TCENV="-e GOTOOLCHAIN=local -e PATH=$TC/bin:$IMG_PATH -e RAGFLOW_NATIVE_LIBS_DIR=/home/alice/ragflow-native-libs"
mode=$1; shift
B=$GO_LAB_BUILD
case "$mode" in
  test)
    BUILDER_EXTRA="$TCENV ${BUILDER_EXTRA:-}" exec flock "$B/.unit.lock" bash "$WT/docker/go-lab-test.sh" "$@" ;;
  mysql)
    BUILDER_EXTRA="$TCENV ${BUILDER_EXTRA:-}" exec flock "$B/.unit.lock" bash "$WT/docker/go-lab-mysql-it.sh" "$@" ;;
  build)
    exec flock "$B/.unit.lock" docker run --rm --network none --read-only --user 1000:1000 \
      --cap-drop ALL --security-opt no-new-privileges \
      --cpus 8 --cpuset-cpus 0-7 --memory 12g --memory-swap 12g --pids-limit 256 \
      --mount type=bind,src="$WT",dst=/src,readonly \
      --mount type=bind,src="$B/go-mod",dst=/build/go-mod \
      --mount type=bind,src="$B/go-cache",dst=/build/go-cache \
      --mount type=bind,src="$B/script-cache",dst=/src/.cache \
      --mount type=bind,src="$B/cpp",dst=/src/internal/binding/cpp/cmake-build-release \
      --mount type=bind,src="$B/bin",dst=/src/bin \
      --mount type=bind,src="$B/deps/cl100k_base.tiktoken",dst=/src/deps/cl100k_base.tiktoken,readonly \
      --mount type=bind,src="$B/native",dst=/home/alice/ragflow-native-libs \
      --mount type=bind,src="$B/tmp",dst=/build/tmp \
      -e GOMODCACHE=/build/go-mod -e GOCACHE=/build/go-cache -e TMPDIR=/build/tmp \
      -e 'GOFLAGS=-p=8 -buildvcs=false' -e GOMAXPROCS=8 -e GOPROXY=off $TCENV \
      -e MODEL_DIR=/opt/ragflow-deepdoc-models -e DEEPDOC_MODEL_DIR=/opt/ragflow-deepdoc-models \
      ${BUILDER_EXTRA:-} -w /src ragflow-go-lab-builder:local /bin/bash -c 'bash build.sh "$@"' _ "$@" ;;
  *) echo "usage: wp17run.sh build|test ..." >&2; exit 2 ;;
esac
