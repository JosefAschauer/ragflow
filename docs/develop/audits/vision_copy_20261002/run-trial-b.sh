#!/usr/bin/env bash
set -euo pipefail
exec docker run --rm --name ragflow-go-vision-trial-20261002b \
  --network none --read-only --user 0:1000 \
  --cap-drop ALL --security-opt no-new-privileges \
  --cpus 8 --memory 12g --memory-swap 12g --pids-limit 256 \
  --tmpfs /tmp:rw,size=536870912,mode=1777 \
  --mount type=bind,src=/home/jo/rf/ragflow_go/vision_sidecar,dst=/sidecar,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/.runtime/vision/python,dst=/lab-python,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/.runtime/vision/site-packages,dst=/lab-python/lib/python3.13/site-packages,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/.runtime/vision/assets,dst=/lab-assets,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/.runtime/vision/rag-res,dst=/lab-assets/rag/res,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/.runtime/vision/nltk-data,dst=/lab-assets/ragflow_deps/nltk_data,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/vision_sidecar/vendor/conf,dst=/lab-assets/conf,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/vision_sidecar/vendor/rag/prompts,dst=/lab-assets/rag/prompts,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/.runtime/vision/capture,dst=/capture,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/spikes/visioncontract/capture,dst=/harness,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow_go/.runtime/vision/results,dst=/output \
  --entrypoint /usr/bin/timeout \
  sha256:765e899aad6a0a7af7eab5afe25a2eaaf7539ef9064a7c7db1619fb9dd856ed9 \
  180 /lab-python/bin/python -B /harness/python_oracle_trial.py \
  --allow-isolated-oracle-trial --trial-b --output-name trial-b.json
