# W6 f2 U3 design: corpus gaps page (2026-11-20)

Unit G3 of `enumeration.md`. Lab web page, sidebar entry and route, coverage service and hook, plus two Go goldens that
pin the coverage answer on both halves of the wire. No Go behaviour change, no sidecar change, no production change.
The dataset evaluation page stays out (enumeration review r2 note).

## Hard facts (verified this session)

- Branch `spike/go-qdrant-rc1` at `0fa714f72`; lab web `dist-8a3b1fb93`. Work happens in worktree
  `/home/jo/rf/ragflow_go-u3gaps` (branch `lab/w6f2-u3`), with `codegraph init` run there and `web/node_modules`
  symlinked to `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules` (lockfile md5 checked first). Format with
  oxfmt, not prettier; the tsc baseline is 61 (U2 record).
- Go routes: `router.go:371-372` (`StartCoverage`, `GetCoverage`).
  - The GET answer is `status, done, total, symbol_map, started_at, finished_at`. A `done` run's result keys are merged
    in (`fork_eval.go:281-334`, `finishRunAnswer` `:359-375`); an `error` run adds `error`. With no run the answer is
    `{"status":"none"}`, and a start answers `runningAnswer` (`:203-213`).
  - The result (`internal/forkeval/jobs/results.go:56-123`) carries `summary` and `buckets` with four keys, in the order
    `absent, weak, covered, unprobed`. It also carries `branch_summary`, `total`, `vocabulary_gaps` and a top-level
    `failed_queries`. Each row carries `concept, query, best_rank, matched, branch, branches, failed_queries`.
- Bucket rule (`results.go:59-68`):
  - `covered` is tested before `failed > 0`, so a **covered row can carry `failed_queries > 0`** (J5,
    `runner_test.go:542-567`).
  - An **unprobed row can carry `best_rank > 0`** with `matched` and `branches` set (J5b, rank 7).
  - `absent` and `weak` rows always have `failed_queries == 0`.
  - The four summary counts add up to `total`, and the per-row `failed_queries` add up to the top-level one.
- The live lab is wired, checked with free GETs on 2026-11-20:
  - `GET /datasets/<music>/coverage` answers `{"status":"none"}`.
  - `GET /symbol_maps` answers `astrology, chemistry, homeopathy, math, music, tarot, tcm`.
  - The eval store (`/ragflow-go/eval-store` in `ragflow-go-app-api-1`) is empty, so no persisted run exists to render
    for free.
  - The lab account's datasets are Psychology, music and TCM.
- POST refusals answer code 102 (unknown map, "No symbol map resolves for this dataset.", probe not ready). The lab's
  `utils/request.ts:198-206` turns every non-zero code into a notification, so the page needs no own error toast (the
  fork relies on the same interceptor). R2/R3 do not check the dataset kind, and an upstream dataset without a
  resolvable domain gets the 102 reason, so the sidebar entry is unconditional, as in the fork.
- Fork source, read-only:
  - `ragflow_p1/web/src/pages/dataset/corpus-gaps/index.tsx` (200 lines) and `hooks/use-corpus-gaps.ts` (89).
  - `services/knowledge-service.ts:583-593` and `utils/api.ts:276-277`.
  - Sidebar `pages/dataset/sidebar/index.tsx:62-66` (`LucideRadar`), route `routes.tsx:80, :218-221`.
  - Prod en has `knowledgeDetails.corpusGaps` (`:510`) and `corpusGapsTip` (`:514`). Prod zh has neither.
  - The fork page hardcodes its other strings in English and has no unprobed bucket.
- Lab today:
  - There is no page, hook, service or API entry for coverage.
  - `listSymbolMaps` is at `knowledge-service.ts:362`. `useSymbolMaps` is at
    `setting/fork-profile/components/use-symbol-maps.ts`; codegraph shows one caller, `SymbolDomainItem`.
  - The sidebar (`pages/dataset/sidebar/index.tsx:32-61`) has five items. The dataset routes are at `routes.tsx:186-210`.
  - The locale pin (`setting/fork-profile/__tests__/locale-keys.test.ts:97-103`) scans two roots. It requires every key
    in en and holds the zh gaps at a ratchet of 58.

## Changes

1. **API and services.**
   - Add `api.datasetCoverage(id)` = `${restAPIv1}/datasets/${id}/coverage`.
   - Add `startCorpusCoverage(id, map = '')`, which POSTs `data: map ? {symbol_map: map} : {}`.
   - Add `getCorpusCoverage(id, map = '')`, which GETs with `params: map ? {symbol_map: map} : {}`.
   - Both go through `request`, like `listSymbolMaps`.
2. **Hook** `pages/dataset/corpus-gaps/use-corpus-coverage.ts`. It ports the fork's `useCorpusCoverage` unchanged in
   behaviour:
   - the query key is `['corpusCoverage', id, map]`;
   - it polls every 3 s while `status === 'running'`;
   - a start invalidates the key.

   The types follow Go, not the fork hook:
   - `CoverageRow` adds `failed_queries`;
   - `CoverageResult` adds `started_at`, `finished_at` and `failed_queries`, plus `unprobed` in `summary` and
     `buckets`.

   Every result field stays optional, because runs persisted before RC-a lack `unprobed`. The lab's `useSymbolMaps` is
   imported from its current file; the fork's duplicate is not ported.
3. **Page** `pages/dataset/corpus-gaps/index.tsx`. It is the fork page with these differences:
   - **Unprobed bucket**, rendered after Covered, with a neutral dot. The order Absent, Weak, Covered, Unprobed is
     fixed in the page code. It shows the rank columns, because J5b rows have a rank.
   - **Run button.** It is disabled while the first GET is loading (review F10, a fork defect too). Otherwise the
     refresh after a start can reuse an in-flight GET that answers `none`, and polling never starts. The page uses
     no template-literal translation keys, so the locale pin sees every key (review F6).
   - **Failed column.** A "Failed queries" column on the Covered and Unprobed tables. Absent and Weak rows cannot fail,
     so they keep the fork's columns.
   - **Summary line.** It shows covered · weak · absent · unprobed. When the top-level `failed_queries` is above 0, it
     adds "· N failed queries".
   - **Missing fields.** A missing `unprobed` reads as 0 rows. A missing `failed_queries`, on a row or at the top
     level (pre-RC-a runs have neither; review F4), reads as 0.
   - **Strings.** Every visible string goes through `t('knowledgeDetails.…')`:
     - `corpusGaps` (the existing prod value), with the page's own strings under `knowledgeDetails.corpusGapsPage.*`;
     - `corpusGapsTip`: the lab adopts the fork page's longer default text, since it describes the selector the page
       has. Prod en's `corpusGapsTip` is shorter and predates the selector; the difference is noted, not ported;
     - the bucket titles and hints, the column headers, the button labels and the empty-state text;
     - a hint for the unprobed bucket: "A probe query failed, so this concept was not fully probed; it is neither
       absent nor weak. Re-run."
   - **Code otherwise.** The status handling, selector, `Card` and layout are as in the fork.
4. **Sidebar and route.**
   - Add the `LucideRadar` item labelled `t('knowledgeDetails.corpusGaps')` with key `Routes.CorpusGaps`.
   - Add `Routes.CorpusGaps = '/corpus-gaps'`.
   - Add a child route `${Routes.DatasetBase}${Routes.CorpusGaps}/:id` that lazily imports the page.
   - There is no Evaluation entry.
5. **Locales.**
   - en: `corpusGaps`, `corpusGapsTip` and the `corpusGapsPage` object.
   - zh: nothing. Prod zh has nothing to port, and i18n falls back to en (U2 design §5).
   - The locale pin gains a third root, `pages/dataset/corpus-gaps`. en is required. The zh ratchet list grows by
     exactly the new keys, and the record names the new count. Those keys join RC-231's scope (untranslated zh labels);
     the record notes them for the register.
6. **Go goldens, both owned by Go tests.** No production Go changes.
   - **G-a**, `internal/forkeval/jobs/testdata/coverage_result_cells.json`.
     - Written by a new `TestCoverageResultGolden` in `runner_test.go` on the harness (covered rank 3). The concepts
       cover every cell. The query loop stops once a concept's rank is 3 or better (`runner.go:576-578`), so the
       order of the queries matters (review F3):
       - `ab`: absent, one query, no ground;
       - `wk`: weak, one query, text at rank 5;
       - `cv`: covered, one query, text at rank 1;
       - `cvf`: covered with one failed query. Query 1 fails (`FailWorker`), then query 2 grounds text at rank 2
         (J5's shape);
       - `up0`: unprobed, rank 0. Its one query fails;
       - `up7`: unprobed, rank 7. Query 1 fails, then query 2 grounds text at rank 7 (J5b's shape);
       - `mb`: covered with two branches. Query 1 grounds text at rank 5 (no stop), then query 2 grounds vision at
         rank 2. `branches` is `["text","vision"]`, and `branch` is `vision`.
     - The test compares `pyvalue.JSONDumps(result)` with the file byte for byte. It also asserts the invariants that
       the golden must keep:
       - the four summary counts sum to `total`;
       - the row `failed_queries` sum to the top-level count;
       - every cell above is present in its bucket.
     - With `UPDATE_GOLDEN=1` (if `build.sh` passes the environment through, checked at implementation; otherwise the
       test prints the dump on mismatch and the file is written from it once), the test rewrites the file.
   - **G-b**, `internal/handler/testdata/coverage_get_done.json`. This is the **whole raw HTTP response body**
     (review F1).
     - Why the raw body: answers are written by `route.Jsonify` (`fork_eval.go:86-87`), which sorts keys, writes
       compact ASCII-escaped JSON and adds a trailing newline. The test helper `evalEnv.call` decodes into
       `map[string]any`, which loses the difference between `3` and `3.0`. So the comparison uses the raw body string
       (`call`'s 4th return), never the decoded `data`.
     - The new handler test stores a run shaped like the runner's (`runner.go:211-220`; review F12) through the real
       store (`env.h.Store.UpdateRun`):
       - `status` `done`, `symbol_map` `tcm`, and `user_id`;
       - `started_at` and `finished_at` as fixed float64 values;
       - `done` and `total` as stored progress. The stored `total` **differs** from the result's `total`, so a
         `finishRunAnswer` that skips a result key is caught for `total` too;
       - `result` = G-a parsed with `pyvalue.JSONLoads`, so the number forms are kept.
     - It then calls `GET /datasets/kb-1/coverage` and compares the raw body with the file byte for byte. The test
       also asserts that `user_id` is absent.
     - This pins the merge across the store round trip, number forms included.
   - **Jest** reads G-b and uses its `.data` as the done answer, so the page is tested on the exact bytes Go serves.
     On the wire the bucket keys come out sorted (`absent, covered, unprobed, weak`), not in the server's dict order
     (review F2). The page renders its buckets in a fixed order and never iterates `Object.keys`.

## Pins (one per cell)

| # | Cell | Test | Asserts |
|---|---|---|---|
| P1 | start, Auto | service test (mock `@/utils/request`) | `post(url, {data: {}})` |
| P2 | start, named map | service test | `post(url, {data: {symbol_map: 'music'}})` |
| P3 | GET, Auto / named | service test | `get(url, {params: {}})` / `{params: {symbol_map: 'music'}}` |
| P4 | status none | page test | empty-state text; button "Run probe"; no bucket tables |
| P5 | running, then done | page test | button disabled, "Probing… 3/10"; a second GET after 3 s (fake timers). When that GET answers `done`, no further GET follows another 3 s later (review F5) |
| P6 | status done (G-b) | page test | four bucket headings, in the order Absent, Weak, Covered, Unprobed, with counts equal to G-b `summary`; the counts sum to `total` |
| P7 | unprobed rank 0 / rank 7 | page test | both concepts inside the Unprobed section; `up7` shows rank 7, matched and branch |
| P8 | covered with a failed query | page test | `cvf`'s row inside Covered shows `1` in Failed queries |
| P9 | top-level failed queries | page test | the summary line shows G-b's `failed_queries`; it is absent when that is 0 |
| P10 | multi-branch row | page test | `mb` shows `text, vision` |
| P11 | status error | page test | `data.error` rendered |
| P12 | pre-RC-a done answer (no `unprobed`; no `failed_queries` on rows or at the top level) | page test | renders three filled buckets and Unprobed (0); the summary has no failed-queries clause; no "undefined"; no crash |
| P13 | Run with Auto / with a picked map; Run while loading | page test | `startCorpusCoverage(id, '')` / `(id, 'music')`, then GET with the same map; the button is disabled until the first GET resolves |
| P14 | sidebar entry | sidebar test | a link to `/dataset/corpus-gaps/<id>` labelled from `knowledgeDetails.corpusGaps` |
| P15 | locale | locale pin | the new root scanned; en resolves every key; the zh ratchet equals the recorded list |
| P16 | Go result shape | G-a test | bytes plus the three invariants |
| P17 | Go GET merge | G-b test | bytes |

Route registration is not pinned in Jest (`routes.tsx` lazy imports do not load under Jest). The browser smoke
covers it.

**Mutants** (each must fail at least one pin; run by a script beside `u2_mutants.py`):
- drop the Unprobed bucket;
- drop the Failed column from Covered;
- summary without unprobed;
- the service sends `{symbol_map: ''}` for Auto;
- no polling while running;
- polling always on, even after `done`;
- Run enabled while loading;
- a template-literal key for a bucket title (P15 has to fail it);
- read `branch` before `branches`;
- the sidebar item removed;
- Go: swap the `covered`/`failed` arms in `coverageResult`;
- Go: `finishRunAnswer` skips one result key;
- Go: `branches` not sorted. Go's map order makes this mutant random, so it runs 20 times and counts as killed if any
  run fails (review F7).

## Verification

- `bash build.sh --test ./internal/forkeval/jobs/... ./internal/handler/...`.
- Jest: the new suites plus the whole web suite (baseline 226 suites).
- tsc: equal to 61.
- oxfmt and oxlint.
- `build.sh --go` is not needed (no non-test Go change). A web build: `dist-<sha>`.

## Deploy and smoke

- Deploy: the U2 procedure (`u2_record.md`): a new `dist-<sha>`, `current` switched, web recreated, and rollback to
  `dist-8a3b1fb93`. Checks: `/` 200, API 200, missing asset 404, and a clean log.
- Browser smoke (Playwright, `u1_browser` harness), at no cost:
  - the sidebar entry navigates to `/dataset/corpus-gaps/<music id>`;
  - the none state renders;
  - the selector lists the seven maps;
  - the en strings show, with no raw keys.
- **Live run (cost: retrieval embedding calls only, no LLM).**
  - Do one probe on the `music` dataset with map `music`, then check that the page reaches `done` and the counts add up
    to `total`.
  - It is not a throwaway: it writes one run into the eval store under `eval_runs/<music id>/`. That entry is removed
    afterwards, and the store was empty before.
  - **This departs from the enumeration** (review F8). The enumeration scopes a paid run to a throwaway, or to the TCM
    copy with an OK. Here it uses the existing `music` dataset, so it **needs the operator's OK** for exactly that.
  - Without the OK, the run uses a throwaway instead: a small document is ingested (embedding calls), probed with a
    map that resolves, then deleted.
  - Immediately before the POST, the store is listed again. A POST replaces the caller's run of that map in a file
    that also holds the caller's other runs (`runner.go:219-222`).
  - A live run cannot provoke the unprobed bucket. That cell is proven only by G-a, G-b and P7-P9.

## Units

- **U3a, Go goldens** (P16, P17). Input: this design. Output: two testdata files and two tests. Failure state: if the
  golden shows a shape that differs from the "Hard facts" above, stop and correct the design before U3b.
- **U3b, web** (P1-P15). Input: G-b. Output: the page, hook, services, sidebar, route, locales and tests. Failure state:
  a pin that cannot reach its cell without a production change is reported, not worked around.
- **U3c, mutants**, after U3a and U3b. Failure state: a surviving mutant goes back to its pin's unit.
- **U3d, deploy and smoke**, after the diff review. Failure state: roll back to `dist-8a3b1fb93` and record the
  failure.

U3b reads U3a's output (G-b), so they run in order, in the same worktree.

## Review route

- This design gets a **regular-tier** review (gpt-6.2-sol). The handover asked for complex tier, but the standing policy
  (global CLAUDE.md, `feedback_review_policy.md`) keeps prose away from gpt-6-astra.
- The diff gets one **astra** pass, scoped to the wire shape: goldens, types and service payloads.

## Review r1

gpt-6.2-sol (`review_u3_design_r1.out`): SHIP WITH FIXES.

- Applied: F1-F8 and F10. F1, F3 and F8 were checked against the code (`fork_eval.go:86-87`,
  `fork_eval_test.go:176-194`, `runner.go:211-222, :562-578`).
- Notes:
  - F9: the "Auto (x)" label shows the caller's newest run across all maps. The fork does the same, so it is a
    register candidate (prod and lab, Low), not U3 work.
  - F11: a refused GET shows the toast, then the idle state, as in the fork.
  - F12: folded into G-b.

## Impact checked

- `SideBar` (`pages/dataset/sidebar/index.tsx:27`): one caller, `DatasetWrapper` (codegraph). No test renders it today,
  so the new item breaks no census.
- `listSymbolMaps`: one caller, `useSymbolMaps`. `useSymbolMaps`: one caller, `SymbolDomainItem`
  (`common-item.tsx:249`). Both are reused unchanged, and the shared query key `['symbolMaps']` keeps one cache.
- `Routes` enum: one member is added and none renamed. No test imports the real `routes.tsx` (tests mock `@/routes`).
- `coverageResult`, `finishRunAnswer` and `GetCoverage`: read only. The new tests sit beside `TestCoverageFailedQueries`
  and `TestGetCoverageRuns`.
- Locales: en only gains keys. The locale pin is the one test that censuses keys, and its edit is part of P15.
