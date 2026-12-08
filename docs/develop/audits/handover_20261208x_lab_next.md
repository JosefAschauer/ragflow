# Handover 2026-12-08x (lab session): U3 smoke wiki fixture built (scripted compile); next is the browser smoke

Supersedes 08w "Next 1" for the fixture part. The operator decisions in 08w, the rest of 08w, 08v and 08n all still
hold. Read 08w first.

## Done this session: the wiki fixture (08w Next 1, option 1)
- **Gate answer: yes.** The chat stub's script mode serves the lab wiki compile. The facts, with file:line
  references, are in `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke_wiki/notes.md` (the lead notes,
  including a correction to the first gate note).
  - The compile runs as the `Compiler` node of a pipeline canvas and reaches the stub through the Go model factory.
  - tcm-copy's default chat model is the stub too, so unpinned paths (dedup consumer, dirty recompile) also land
    on the stub.
- **The fixture is live in the lab**, all throwaway:
  - template group `e20c84fda6084eb8893b2bac3159e315`, wiki template `e6634a81d254408dadf55c5c71f9c012` (entity
    mode, `llm_id` and `embedding_model` pinned);
  - pipeline canvas `52f1f38cb71243a79a28354542ddc738` (from `internal/agent/templates/compiler.json`), version
    `426eaea0322443528354295337802733`;
  - upstream-kind dataset **`74bc304c10734f3db8bd358c2df7235e`** (`c46-smoke-wiki-20261208`), doc
    `8fbb31f4a8694f1395aa281c090bc6cc` (`kestrel.txt`, COMPLETED).
- **Wiki pages:** `entity/org/kestrel-labs`, `entity/product/mirelle-engine`, `concept/thermal-cascade-cooling`.
  - The pages cross-link across page types, and `source_doc_ids` = [the doc].
  - `/commits` total is 0; Save creates the history entries.
- **Stub run `c46wiki3` is left open on purpose** (script `smoke_wiki/stub_run3.json`, no default). The compile
  made 4 requests, all hits.
  - Any later model call (Save → dirty recompile, the dedup consumer) appears in
    `.runtime/chat-stub/transcripts/c46wiki3.jsonl` and misses loudly.
  - Check that file after the smoke, then `ctl end c46wiki3`.
- **API helper:** `smoke_wiki/api.sh METHOD PATH [BODYFILE]`. It calls the lab API inside `ragflow-go-app-api-1`
  with the tcm-copy token.

## Open findings (lead to classify; not yet in the register or ledger)
- **F-pack:** the lab app (`/ragflow-go`, `docker/Dockerfile.go-lab-app` + `compose.go-app.yml` binds) lacks
  `internal/ingestion/knowledge_compile/templates/` and `agent/templates/`.
  - On the live lab, `GET /compilation-templates/builtins` and `/wiki-presets` answer `[]`.
  - The upstream `Dockerfile:279,283` copies both directories. wp17's lab compose is the same.
- **F-embd:** the Compiler takes its embedder from template/params `embedding_model` or the tenant default, never
  from the dataset's `embd_id` (`knowledge_compiler/component.go:161`, `task/knowledge_compiler_wiring.go:599`).
  - With no tenant default, the wiki compile fails at "save MAP versions".
  - Compare with upstream v1.1.0 before calling it a defect.

## Next 1: the browser smoke itself
- **Bundle:** reuse `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke/src/web/dist`. `tree.txt` =
  `a8806fc13`, the final U3 tree, and `vite_build.log` rc 0. Re-check `git -C /home/jo/rf/ragflow_go-wp17
  write-tree` == `a8806fc13` first.
- **Serving:** run a throwaway second web container on `127.0.0.1:13001`. Do not touch `:13000`.
  - The `:13000` container is `ragflow-go-web-web-1`: image `ragflow-go-lab-app:local`, the dist mounted at
    `/usr/share/ragflow-go-web`, confs `docker/nginx/ragflow.go-lab.conf` → `/etc/ragflow-go-web/nginx.conf` and
    `docker/nginx/proxy.conf`, network `ragflow-go-lab_web-ingress`.
  - Copy its entrypoint/command from its compose file.
- **Login:** `tcm-copy@lab.invalid` (memory `reference_lab_dataset_kind_upstream.md`). Open dataset `74bc304c…` →
  wiki view.
- **Checklist:** 08v Next 1 and `inputs/u3/report_c46.md` "For the browser smoke" (rounds 1 and 3):
  - the version view is not editable;
  - a wiki-link click from a version view;
  - Save → modal → new history entry;
  - a left-panel re-select from the version view and from the detail error state;
  - F2c/Q-1, the editor text after Back to a cached page;
  - F2: no frame with the new page and the old version badge;
  - F-a's paint question.
- **Also on the checklist:** the VLM picker, the fork settings headings, and the single Save in the upstream create
  dialog.
- **Paint questions:** use a MutationObserver plus a rAF sampler, also under CDP CPU throttling (08w).
- **No chat Save of `vlm`** before 08v item 2.
- **After the smoke:**
  - read `c46wiki3.jsonl` (it should hold only expected requests), then end the run;
  - delete the fixture: dataset, then canvas (`DELETE /api/v1/agents/<id>`), then group;
  - stop the `:13001` container.
- **Then 08v items 2-6.**

## Prod line
- Unchanged from 08w. The next free register number is **RC-579**.
