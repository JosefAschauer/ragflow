# Operator decisions on plan_v1 (2026-10-18)

| id | decision | effect on plan_v1 |
|---|---|---|
| D1 | **Both** UIs render chat answers with vision citations: an rf-chat lab instance (W6 f3, 10-18 h) **and** the fork's citation UI ported into the lab web (30-50 h) | Adds a work item W6 f3b "port the fork's citation, crop and evidence-jump UI into web/" (fork files: `citation-crop-image.tsx`, `citation-utils.ts`, `document-preview/evidence-jump.ts` and the 16 `vision_*`/`canonical_image_id` files). Playwright acceptance A5/A6 runs in both UIs. Total moves to about 173-306 h with contingency. |
| D2 | The two new egress routes from the api (OpenRouter :443 over a TLS-preserving forwarder, jina-reranker-m0 :8000) are approved as an L14 amendment, **always on** while the lab is up | W1 makes them standing services, not session-only. Record a spend cap on the OpenRouter key as a recommendation, not a gate. admin inherits the reach (shared netns); state it in L14. |
| D3 | No Q1-e-style chat oracle | Parity is live acceptance A1-A12 with the production TCM models, plus a structural comparison on about 10 production TCM questions (read-only). Answer quality is a separate gate. |
| D4 | The lab UI is served by an nginx lab web container published on 127.0.0.1 only | W6 f1 as planned; topology amendment recorded. |
| D5 | Fix RC-1 in the lab (stable `insert_citations` order), with its production fix in the register | Inside W3. |

Other operator instructions in force:
- The live chat and grounding models are exactly production's TCM dialog models (`qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible` via https://openrouter.ai/api/v1; rerank `jinaai/jina-reranker-m0@default@VLLM`). Re-read the production dialog row `7e44d1a33d9411f1b9f73b0066ccd637` read-only before copying.
- Frontend plus wiring is in scope.
- RC-19 is parked (register entry).
- Budget: the effort is past its 80 h estimate. Rank by necessity, and park anything not needed.
