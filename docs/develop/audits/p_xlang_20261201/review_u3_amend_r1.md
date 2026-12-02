# U3 amendment review r1 (codex gpt-6.2-sol default profile + lead-side verification) — REVISE

R1 U3-D | High | LiteLLM keys (instances 9fd4bfca/34c02f7c/e687ed42, keylen 7) are copied but Q1 approved x.ai/HF/DashScope keys only; Q2 approved reachability. Contradicts ENUMERATION.md:253. Evidence ENUMERATION.md:277-278,340-341; xl_q8.out. Scope: U3-D text, or explicit operator OK.
R2 U3-N | Medium | allow entries resolved at worker start, no catch: canonical_bootstrap.py:104-112, canonical_answer.py:1040-1041. Entry without extra_hosts -> gaierror -> no answer worker -> all fork chats down. State: same api recreate; rollback removes both together.
R3 U3 place 6 / U3-N | Medium | "block every other port" of 4 forwarder IPs = ~262k --block args; l14_probes.sh:37-40 passes one argv entry per target; ARG_MAX 2 MiB. Name a finite port set (golabegress listens on one port, tools/golabegress/main.go:25-40).
R4 U3-N probes | Medium | negative matrix lacks forwarder uplink-side IPs (api+ingestor) and real provider IPs/LAN hosts beyond 192.168.178.70:4000 from api.
R5 U3-N probes | Low | vantage of TLS/health gating checks unstated; run in ragflow-go-app-api-1 by name.
R6 U3-N/L14 | Low | go_lab_rebase_prompt.md:668-669 "lab model instances keep production's base_urls": amendment must record LiteLLM exception.
R7 U3-N/U3-D rollback | Low | network rollback after U3-D leaves active rows (fail closed at canonical_answer.py:221). Say whether data goes too.
R8 U3-D | Low | "Writers reached" = readers, incomplete list (llm_credentials.go:155-163,316-329; forkquery/route/models.go:154; ingestion forkrun chatmodel.go:280, visionmodel.go:110; dispatch_model.go:290,355; model_service.go:393,1213,1804). All read instance extra.base_url. No lab dialog/KB/user_tenant/canvas references copied ids/names.
R9 U3-D | Low | BaseModel timestamps not in field list (nullable).
R10 pre-existing | Low | Go OpenAI-compatible request body sends ___OpenAI-API suffix (base_model.go:576-579); Python strips it (chat_model.py:1673). Register, not U3.

## Applied (lead, 2026-12-02)

- R1: operator OK 2026-12-02, "Copy the LiteLLM key" (ENUMERATION.md, U3 amendment, Q1).
- R2-R9: applied in ENUMERATION.md, U3-N and U3-D, each marked "amendment r1 Rn".
- R10: registered as RC-381 (class C).
