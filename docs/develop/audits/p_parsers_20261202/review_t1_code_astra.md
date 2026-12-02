# T1 astra review (0023b9faf..b647c0bff, worktree ragflow_go-p-parsers)
Reviewer: codex gpt-6-astra (profile: default), codex 0.173.0, exit 0, tree untouched. Raw: scratchpad/codex_t1.out

## F1 (Medium, regression in reach; mechanism pre-existing on chat/TOC lane)
UNIT: U3-U6 image slot admission
VERDICT: FAIL
REASON: Go admission accepts image api_base hosts that the sidecar's _model_endpoint refuses (hostname regex [A-Za-z0-9.-]{1,253}: '_' and IPv6 literals refused); the refusal surfaces only in read_image_slot at parse, after the run's purge.
EVIDENCE: internal/ingestion/forkrun/runner.go:767 (ChatEndpoint on image model), chatmodel.go:478-496 (scheme + non-empty Hostname only), visioncanonical/index.go:247-262 (validChatField: identifier(APIBase) only), vision_sidecar/canonical_index.py:76-82 (_model_endpoint regex), canonical_index.py read_image_slot -> _model_endpoint, runner.go purge after admitModels (~:406).
SCOPE: image admission in admitModels (or ChatEndpoint shared by chat+image); Go must apply the sidecar's host grammar before purge. Chat lane same gap pre-existing -> register.

## Verified clean
- Q1 key sets/null/types: plan result 12 keys both sides, verdict 7 keys both sides, invalid => figure_description false both sides; request envelope 8 keys, only image_model_config nullable, flag literal bool both sides; image config key sets, max_tokens int, model_type vision, mode, ref<=512 agree.
- Q2: read_image_slot enforces figures == (config or flag), never both; Go admitModels produces slot iff verdict/plan flag; all inputs from one in.Defaults; AdmitDocuments*/admitForkReparse(As) -> admitResources -> admitModels before purge.
- Q3: latch first-wins under lock, code+message kept; carrier TaskCanceledException (Exception) queued by @timeout target, wait loop cancels pending, pdf wrapper re-raises; compute raises recorded code also when swallowed; index FAILURE_MESSAGE path unchanged when FAILURE None; no import cycle.
- Q4: chat/image2text lanes: success paths identical; error classification for Image2TextConfig unchanged; n==1 branch unreachable on chat lane (ChatConfig routes no-@ refs to by-id).

## F1 addendum: same class also covers api_base length: Go Call->ValidateRequest identifier(APIBase) <=255 bytes (forkrun/sidecar.go:55), admission has no length check. Purge cited: runner.go:408-409.

## F2 (Low, regression, VERIFIED)
UNIT: U5 figure_job/latch. A non-Exception BaseException other than SideEffectDenied in a figure job records failure_code() = "runtime_failure:<Name>:<module>"; raise_recorded_failure re-raises SideEffectDenied(that string); main's failure_code filters [a-z_]{1,64} -> "boundary_failure". Code loses its diagnostic; failure doc dropped (code mismatch; message was None anyway). Evidence: canonical_bootstrap.py:450-453, canonical.py:373-376, 473-475.
SCOPE: raise_recorded_failure / failure_code only.

## F3 (Low, SUSPECTED, informational)
Exit after a figure failure waits for in-flight jobs: shared_executor (figure_parser.py:234) workers block on result_queue.get() without timeout (ENABLE_TIMEOUT_ASSERTION unset); interpreter shutdown joins them. Bounded by the VLM client timeout, not a hang. Fork-identical mechanism.

## Verdict: APPROVE WITH CHANGES (Codex said REVISE with F1 High; downgraded: needs non-default hostnames/long base_url, doc fails by name, mechanism pre-existing on chat lane).
