# Register triage 2026-12-01: hard facts and rubric (binding for every classifier)

Repository: `/home/jo/rf/ragflow_go` (lab, branch `spike/go-qdrant-rc1`). Production fork: `/home/jo/rf/ragflow_p1`
(read-only; never write there). The register: `docs/develop/production_bug_register.md` (6,860 lines; DO NOT EDIT it,
or any other repository file; you write only your output file in the scratchpad).

## Facts already verified by the lead (do not re-derive)

- The lab runtime is Go `27e0bc2b` (api, ingestor, admin), web `dist-da41bb363`. Server behaviour lives in Go under
  `internal/` (routes: `internal/router/router.go`; fork-profile chat: `internal/service/chat_fork.go`, refusals list
  `forkRefusals`). Fork-profile datasets run vendored production Python through the sidecar
  `vision_sidecar/canonical*.py` modes (plan, bootstrap, index, enrich, vg, abstain, query, answer, admit, probe,
  validate). The vendored tree is `vision_sidecar/vendor/` and its file list is `vision_sidecar/manifest.json`
  `files` (1,386 paths). A vendored file is only REACHED if a canonical mode (or the lab test suite, for test-only
  entries) imports and calls the defective code. The lab does NOT run the production Python API server, the
  production task executor as a service, or the production web UI.
- Each record in `records.json` carries pre-computed `py_vendored`, `py_not_vendored`, `py_lab_own`, `go_paths`
  (path strings from the entry text checked against the manifest) and `lab_status_hint` (regex hits). These are
  hints; confirm against source before relying on them.
- Production usage census (`docs/develop/audits/readiness_20261107/prod_usage_census.md`, 2026-11-07), the rows that
  matter:
  - IN USE: naive (22 datasets) and book (3) parsing; PDF 84 % of 11,229 docs, picture parser 1,394 docs, html 183,
    epub 110, doc 51, docx 20; DeepDOC 15 / Docling 8 / VLM layout 1 dataset; `pipeline_id` 1 dataset; vision RAG on 9
    datasets; artifact enrichment on 4 datasets (272 tasks, all in 90 days); toc_extraction 3 datasets;
    auto_keywords 1 dataset; chat: 18 active dialogs, 129 conversations updated in 90 days (5 dialogs),
    refine_multiturn 9 dialogs, cross_languages 6 dialogs; rerank jina-reranker-m0 on 7 dialogs; connectors: 5
    webdav + 1 google_drive, 8 datasets, 6 auto_parse; 5 users / 5 tenants; models through OpenAI-API-Compatible,
    VLLM, HuggingFace, OpenRouter, api.x.ai, HF router, DashScope.
  - NOT IN USE (0 or near 0): RAPTOR (0 tasks ever), GraphRAG builds (0 in 90 days), mindmap, wiki, skill,
    structure graph/mindmap, timeline, session graph/essence tasks (0), `use_kg` 0 dialogs, reasoning 0, tts 0,
    keyword 0, toc_enhance 0, auto_questions 0, search apps 0, agent canvas runs 0 (none released, none reference a
    dataset), `api_4_conversation` (OpenAI-compatible / agent / chatbot API sessions) 0 in 90 days, parser ids other
    than naive/book/picture/paper 0 docs, no xlsx/csv/pptx docs. Visual graph: 2 datasets, 2 tasks in 90 days
    (marginal). The census did not count file-manager use, chunk edits, or memory.
- Census Q8 SETTLED (lead, 2026-12-01): production's chat UI rf-chat (`/home/jo/rf/rf-chat`, live container
  `rf-chat-gui`, `RAGFLOW_API_KEY` set, base `http://ragflow_test:9380`) is an API-token client. It sends
  `Authorization: Bearer <tenant API key>` to: `/api/v1/chats` (list/get/create/update), `/api/v1/chats/{id}/sessions`
  (CRUD, messages), `/api/v1/chats/{id}/completions`, `/api/v1/datasets` and `/datasets/{id}/documents` (+ `/parse`,
  per-document get/delete; its notes dataset), `/api/v1/documents/images/{id}`, `/api/v1/documents/{id}/preview`,
  `/api/v1/eval/citation_feedback`, `/api/v1/datasets/{id}/gold_cases`. It never calls the OpenAI-compatible routes,
  Ask/search/searchbots, `/retrieval`, agents or chatbots. In the fork the session routes write the `conversation`
  table (`api/apps/restful_apis/chat_api.py:1209-1236`), which is why `api_4_conversation` shows 0 while
  `conversation` shows 129 updates. So: API-token chat/session/completion routes ARE in census use (via rf-chat);
  OpenAI-compatible, Ask/search, agent routes are NOT.
- The lab's own rf-chat instance (rf-chat-go, decision D21) does not exist yet; Go lacks
  `POST /api/v1/chats/:chat_id/completions` today (go-live package P-RFCHAT adds it).

## Go-live packages (for class B; name the package id)

Order approved by the operator 2026-12-01. A class-B entry must sit in code the package writes or rewrites; name the
file overlap.
- **P-RFCHAT** (WP5): `/chats/:id/completions` alias, session `user_id` for API-token callers, the session routes rf-chat
  uses, rf-chat-go instance, recorded session. Go chat handlers/services (`internal/handler/chat*.go`,
  `internal/service/chat_fork.go`, `chat_pipeline.go` stream framing as rf-chat consumes it), router.
- **P-XLANG** (WP4 subset): lift the cross_languages refusal for fork chat (vendored query/answer path
  `cross_languages` handling, `chat_fork.go` refusal) and https egress for api.x.ai, router.huggingface.co, DashScope.
- **P-DEPLOY** (WP13): production compose, owned Jina/reranker services, `--migrate` runbook, backup/restore.
- **P-PARSERS** (WP6): picture, book, html, .doc, .docx, md/txt/csv/xlsx/json parser branches on fork datasets;
  parse-time model transport (figure description, auto_keywords, metadata, tag_kb); VLM layout; `pipeline_id`;
  parent chunks / heading prefix. Vendored `deepdoc/`, `rag/app/*.py` parsers, `rag/flow/`, `vision_sidecar/canonical_plan.py`
  refusals, Go `internal/parser`, `internal/deepdoc`, `internal/ingestion` parse paths.
- **P-SYNC** (WP11 subset): syncer into fork-profile datasets (admission, sidecar mounts) and the RUNNING-orphan
  reaper. Go `internal/syncer`, `internal/service/*sync*`, admission (`forkrun/admit.go`), task status reaping.
- **P-RC267** (RC-267 step 4 + next re-vendor of production's RC-357 settings code; RC-376 rides with it): vision
  collection generation naming, `dataset_api_service.py`, `vision_rag.py` settings, Go settings route
  (`internal/forksettings`), the name helper. Enumeration `docs/develop/audits/rc267_step4_lab_enum_20261201/README.md`.
- **P-WP0LATE**: the WP0 late-write fix (design exists, not implemented).
- **P-REVENDOR-CHAT**: none exists as a package; do NOT invent packages. If an entry needs a re-vendor that no listed
  package does, it is A (if the A test holds) or C.
- Operator decision pending, not a package: chunk add/edit/switch on fork datasets (WP1+WP7). Entries that live only
  there are C with trigger "operator puts chunk editing in go-live scope".

## Classes (operator, 2026-12-01; memory `feedback_lab_triage_classes.md`)

First decide the STATE:
- **DONE**: fixed AND deployed in the lab (cite the lab commit / deploy line in the entry), or already closed in the
  lab with evidence in the entry. No class needed. A fix that is merged but not deployed is OPEN-unless-the-entry-says
  deployed; say "fixed, not deployed" in `note` and classify.
- **OPEN**: everything else. Then exactly one class:
- **A, fix before go-live:** reaches a lab path the census shows in use AND loses data, gives a wrong answer or
  citation, or makes the lab worse than production today. Evidence: the census row + the harm + the lab path
  (file:line of the lab caller).
- **B, ride along:** sits in code a listed go-live package writes or rewrites; fixed inside that package. Evidence:
  package id + the file overlap.
- **C, after go-live, with a re-check trigger:** a Low fork bug the lab merely shares, or a path with no census use.
  Evidence: why (severity / census row showing no use) + a CONCRETE trigger (e.g. "a dialog enables use_kg", "RAPTOR
  task created", "operator puts chunk editing in scope", "the next re-vendor of file X").
- **D, close:** no lab reach — not vendored, vendored but not run, or Go owns the route — OR production-only by
  construction. D CLOSES an entry, so it is the costly error:
  - "not vendored" must be confirmed: the path is absent from `manifest.json` `files` (state it).
  - "vendored but not run" or "Go owns the route" needs a CITED caller absence or `router.go` line (e.g. the Go route
    that serves it, or the canonical modes that do not import the module, checked with Grep).
  - No citation → **UNSETTLED**, never D.
  - "Upstream replaces the code" is NOT a D reason yet (the upstream delta report comes after this pass). For
    ingestion / deepdoc / parser / syncer entries set `upstream_recheck: true`.
- **UNSETTLED**: you could not settle reach or class within budget; say exactly what is missing.

Lab-found Go entries ("lab Go", Go paths): test whether the Go route/path is in census use (route-in-use test), not
the vendored test. Lab test-harness-only defects (harness, vendored tests, CI): C (trigger: the next change to that
harness/test) unless they hide a real defect on a used path, or D if the harness is gone (cite).

Seeded calls — confirm or contradict explicitly in `seed`: RC-267 B (P-RC267); RC-376 B (P-RC267); RC-377 C unless
PageRank use is shown; re-check 2026-11-23 "before go-live": RC-244, RC-247, RC-249, RC-258, RC-255, RC-256, RC-101,
RC-104, RC-123, RC-57 (and closure checks RC-112, RC-113, RC-114); "after go-live" Low: RC-251, RC-252, RC-253,
RC-257.

Group/parent entries (an entry that only splits into child RCs, e.g. RC-232 → 232a/232b): state follows the children;
put `class` "-" and `note` "parent of …" unless the parent carries its own open defect.

## Clarifications from the calibration slice (binding)

1. Several bullets in one entry: the LATEST dated lab bullet wins (entries often keep old "Lab: open" bullets above a
   later "fixed and deployed" bullet).
2. DONE through the vendor: `vision_sidecar/` is bind-mounted live, so a fix whose code is in the vendored tree counts
   as deployed for vendored Python only if you cite the vendored file:line that carries it. If the entry text says
   otherwise ("not re-vendored yet"), still DONE, and add `"register_stale":true` to the line.
3. A versus C on a census-used path: A needs a deterministic code defect (data loss, wrong answer or citation, or lab
   worse than prod) that has a fix path. A shared fork model-behaviour gap with no known fix, an unreproduced
   suspicion, or a config/precondition matter is C with a trigger; say in `note` that it is on a used path.
4. Parent with mixed children (some DONE, some open): state OPEN, class "-", note naming the open children.
5. A DONE entry contradicting a seed is reported as `seed: "contradict: done in lab <date>"`.

## Output (one JSON object per line, append to YOUR output file only; one line per record id, no omissions)

```
{"id":"RC-123","state":"DONE|OPEN","class":"A|B|C|D|UNSETTLED|-","package":"P-…|","reach":"vendored-run|vendored-not-run|not-vendored|go-lab|lab-harness|prod-only|unknown","census":"<census row or 'no use: …'>","evidence":"<file:line / commit / audit path; the lab caller for A, the overlap for B, the absence citation for D>","trigger":"<C only>","severity":"<as registered, or 'unstated'>","upstream_recheck":true|false,"seed":"<confirm|contradict: why|>","note":"<≤1 sentence>"}
```

Keep `evidence` and `note` short (≤ 300 chars each). Search with the Grep/Glob/Read tools (or `codegraph` CLI for Go
symbols), not shell grep over large trees. Never write anything under `vision_sidecar/vendor/`, never run pytest,
never touch containers.
