#!/bin/bash
# usage: go_build.sh <worktree>  -- `bash build.sh --go` in the offline builder (docker/go-lab-test.sh's mounts) on the
# private build root build-r36 (its own bin/: never build-rc3/bin, the lab's deployed binary).
W=$1; B=/home/jo/rf/ragflow-go-lab/build-r36
exec timeout 3000 docker run --rm --network none --read-only --user 1000:1000 \
  --cap-drop ALL --security-opt no-new-privileges \
  --cpus 8 --cpuset-cpus 0-7 --memory 12g --memory-swap 12g --pids-limit 256 \
  --mount type=bind,src="$W",dst=/src,readonly \
  --mount type=bind,src="$B/go-mod",dst=/build/go-mod \
  --mount type=bind,src="$B/go-cache",dst=/build/go-cache \
  --mount type=bind,src="$B/script-cache",dst=/src/.cache \
  --mount type=bind,src="$B/cpp",dst=/src/internal/binding/cpp/cmake-build-release \
  --mount type=bind,src="$B/bin",dst=/src/bin \
  --mount type=bind,src="$B/deps/cl100k_base.tiktoken",dst=/src/deps/cl100k_base.tiktoken,readonly \
  --mount type=bind,src="$B/native",dst=/home/alice/ragflow-native-libs \
  --mount type=bind,src="$B/tmp",dst=/build/tmp \
  -e GOMODCACHE=/build/go-mod -e GOCACHE=/build/go-cache -e TMPDIR=/build/tmp \
  -e 'GOFLAGS=-p=8 -buildvcs=false' -e GOMAXPROCS=8 -e GOPROXY=off -e GOTOOLCHAIN=local \
  -e MODEL_DIR=/opt/ragflow-deepdoc-models -e DEEPDOC_MODEL_DIR=/opt/ragflow-deepdoc-models \
  -w /src ragflow-go-lab-builder:local /bin/bash -c 'bash build.sh --go'
