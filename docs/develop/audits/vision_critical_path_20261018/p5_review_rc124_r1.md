# RC-124 review of 21018c7df (in progress)

## F1 (High, VERIFIED) vendored fork test now fails against the fixed load_model
UNIT: vendored test vision_sidecar/vendor/test/unit_test/deepdoc/vision/test_ocr_provider_selection.py
VERDICT: FAIL
REASON: FakeSession.__init__(self, model_file_path, *, options, providers, provider_options=None) (line 57) requires
keyword-only `options` and has no **kwargs; load_model now calls with sess_options= -> TypeError (unexpected kw
'sess_options' / missing 'options') in both test_load_model_uses_cpu_* and test_load_model_uses_cuda_only_*.
The fork test encodes the RC-124 bug. Same file exists in ragflow_p1 (line 57): prod fix steps must include it.
EVIDENCE: test_ocr_provider_selection.py:57, ocr.py:123,130; codegraph callers load_model lists both tests.
SCOPE: change `options` -> `sess_options` in FakeSession; record as lab change (manifest + LAB_CHANGES, RC-124,
fork sha f0fa799e...); register RC-124 Fix line: name the prod test too.

## Verified clean (so far)
- ocr.py both branches fixed; only session builder for det/rec/layout (callers ocr.py:144, :422, recognizer.py:47).
- symbol_classifier.py:79 builds without options (not RC-124).
- manifest bytes 29961 / sha e1aff182 match file; lab_change keys match record_lab_changes; LAB_CHANGES fork sha.
- README count 36 = ls test_*.py.
- Pins: cache cleared setUp+cleanup; env read inside load_model under patch.dict; closure resolves module-global
  pip_install_torch (patched via patch.object) and `import torch` via sys.modules at call time -> CUDA branch taken.

## F0 (Critical, VERIFIED by probe) fix breaks every CPU OCR det/rec and layout inference
Codex sol P1, reproduced independently (scratchpad/probe_arena.py, throwaway lab-image container, --network none):
sess_options det FAIL InvalidArgument ... Did not find an arena based allocator registered for device-id combination in the memory arena shrink list: cpu
sess_options layout FAIL (same)
options det OK (1,1,32,32); options layout OK (1,300,6)
Cause: ocr.py:96 enable_cpu_mem_arena=False now applies, but ocr.py:131 still adds memory.enable_memory_arena_shrinkage=cpu
to run_options, which callers pass to every run (ocr.py TextRecognizer/TextDetector, recognizer.py:411).
The pins only inspect session config, so they pass on a build that cannot parse. Register Fix recipe would break prod too.
