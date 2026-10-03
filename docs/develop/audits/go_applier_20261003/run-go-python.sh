#!/usr/bin/env bash
# Public-fixture acceptance invocation; never mounts a production checkout.
set -euo pipefail
trial_dir=${1:?provide the newly prepared temporary fixture directory}
result_file=${2:-result.json}
[[ $trial_dir =~ ^/tmp/ragflow-go-canonical-roundtrip\.[A-Za-z0-9]+$ ]]
[[ $result_file =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]]
[[ -d $trial_dir && ! -L $trial_dir ]]
[[ ! -e $trial_dir/$result_file && ! -L $trial_dir/$result_file ]]
lab_root=/home/jo/rf/ragflow_go
exec rtk proxy docker run --rm --name ragflow-go-canonical-roundtrip \
  --network none --read-only --user 0:1000 \
  --cap-drop ALL --security-opt no-new-privileges \
  --cpus 8 --memory 12g --memory-swap 12g --pids-limit 256 \
  --tmpfs /tmp:rw,size=536870912,mode=1777 \
  --mount "type=bind,src=$lab_root/vision_sidecar,dst=/sidecar,readonly" \
  --mount "type=bind,src=$lab_root/.runtime/vision/python,dst=/lab-python,readonly" \
  --mount "type=bind,src=$lab_root/.runtime/vision/site-packages,dst=/lab-python/lib/python3.13/site-packages,readonly" \
  --mount "type=bind,src=$lab_root/.runtime/vision/assets,dst=/lab-assets,readonly" \
  --mount "type=bind,src=$lab_root/.runtime/vision/rag-res,dst=/lab-assets/rag/res,readonly" \
  --mount "type=bind,src=$lab_root/.runtime/vision/nltk-data,dst=/lab-assets/ragflow_deps/nltk_data,readonly" \
  --mount "type=bind,src=$lab_root/vision_sidecar/vendor/conf,dst=/lab-assets/conf,readonly" \
  --mount "type=bind,src=$lab_root/vision_sidecar/vendor/rag/prompts,dst=/lab-assets/rag/prompts,readonly" \
  --mount "type=bind,src=$lab_root/.runtime/vision/hf-cache,dst=/lab-hf,readonly" \
  --mount "type=bind,src=$trial_dir,dst=/trial" \
  --env VISIONCANONICAL_CONFIG=/trial/trusted.json \
  --env VISIONCANONICAL_REQUEST=/trial/request.json \
  --env "VISIONCANONICAL_RESULT=/trial/$result_file" \
  --entrypoint /usr/bin/timeout \
  sha256:765e899aad6a0a7af7eab5afe25a2eaaf7539ef9064a7c7db1619fb9dd856ed9 \
  210 /trial/helper -test.run='^TestManualProcessorRoundTrip$' -test.v
