# T1 fix review (71529435b) - in-progress notes (lead-side Claude verification)

## Probes
- Python 3.13.11 (lab ingestor image) urlsplit vs Go 1.27.1 url.Parse copy of modelEndpoint: 35+ edge inputs.
- No input found that Go accepts and Python refuses.
- Go refuses / Python accepts: trailing space "http://h/ " (NEW refusal; was accepted by old Go cloud check),
  >255-byte base (NEW), Kelvin-sign host U+212A (NEW, Python lowercases to 'k'), tab/invalid %-escape/backslash
  userinfo (pre-existing: old code also url.Parse).

## Candidate finding N1 (Low, regression, abstain lane only)
- modelEndpoint's identifier part (255 bytes, TrimSpace) is narrower than validAbstainSlot, whose comment
  (internal/visioncanonical/abstain.go:280-283) states the sidecar applies no identifier cap or whitespace rule.
  On index chat/image and enrich lanes validChatField (index.go:247-252) already applies identifier(): no change there.

## F2
- RecordedFailure raised only by raise_recorded_failure (canonical.py:381), called only in compute (469,472).
- Recorded codes: "parser_failure" (canonical.py:404) or failure_code(error) (canonical_bootstrap.py:451-452): already
  reported shapes. Catch sites of SideEffectDenied unaffected (subclass). Safe.

## Codex gpt-6.2-sol (default profile) result: REVISE; findings confirmed
- C1 Medium regression: 255-byte cap breaks abstain golden "ab long api_base" (vision_sidecar/testdata/abstain_frames.json:132)
  via resolveModel (command.go:405) -> ChatEndpoint -> modelEndpoint (chatmodel.go:492). Verified: golden exists; Go tests
  pin it only through validAbstainSlot, not through resolveModel, so suites stay green. Same for "...# " trailing space.
- C2 Low regression: Kelvin-sign host (U+212A) - Python .hostname lowercases to ASCII; Go regex on case-preserved host refuses.
  Verified by both probes. forkquery/route.modelEndpoint (route.go:897) already models this with pyvalue.Lower.
- F2 safe (both reviewers).

## Advisor follow-ups (verified)
- Go probe re-run with go 1.27 (repo go.mod): bracketed non-IP hosts ([h], [h]:80, [1.2.3.4], [v1.h], [h.x]) refused by Go;
  Python refuses all but [v1.h] (pre-existing Go refusal). Go-accepted set (17 inputs) all accepted by Python. F1 closed.
- Golden "ab long api_base": stub mode, api_base 322 bytes. Go consumer abstain_test.go loads frames via decodeAbstainFrame
  (validator), not resolveModel -> suites stay green.
- tenant_llm.api_base is size:255 (internal/entity/tenant_llm.go:28): >255 reachable only via operator chat_stub_url
  (stub mode); padded base (trailing space) reachable in cloud. -> C1 downgraded to Low.
- visualgraph admitModels (visualgraph.go:115) never sets toc/figures -> ChatEndpoint not reached there.
