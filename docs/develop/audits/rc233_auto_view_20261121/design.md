# RC-233 design: the corpus-gaps "Auto" view reads the run of the map Auto resolves

Status: r2, after sol r1 and r2 (both SHIP WITH FIXES; `review_r1.md`, `review_r2.md`). The review cap is reached:
the remaining risk is in `review_r2.md`, and the implementation diff gets its own review. Prod + lab:
the same change applies to prod `coverage_api.py` and its page, and is sent to the prod session before any
implementation.

## Hard facts (verified 2026-11-21)

- R2 `POST /datasets/:id/coverage` with no `symbol_map` resolves the map:
  - `symbols.Detect` reads the dataset's `parser_config.symbol_domain`. A row read error is logged and the row
    skipped, then Detect falls back to the documents' `domain` meta values. A meta read error returns nil.
  - `symbols.Select` keeps the candidates present in the probe pool's `Available` list.
  - One candidate starts it; zero or several refuse with Select's reason (lab `internal/handler/fork_eval.go:218-266`;
    prod `coverage_api.py` start, which resolves over the filesystem maps with no probe-pool dependency).
- R3 `GET /datasets/:id/coverage` with no `symbol_map` returns the caller's newest-started run of **any** map (lab
  `fork_eval.go:281-313`; prod `coverage_api.py:263-280`). Prod's comment gives the reason: "the map is auto-scoped
  server-side, so the poller doesn't know its name".
- Callers of R3 without `symbol_map` (explorer enumeration, re-checked by sol r1 with codegraph and Serena):
  - the web Auto view, lab and prod (`corpus-gaps/index.tsx` → `useCorpusCoverage` → `getCorpusCoverage`);
  - recorded evidence only, not live clients: `audits/readiness_20261107/wp9_acceptance/scripts/run_restart.sh:30`,
    `audits/w6_f2_gap_20261120/u3_smoke/` (`smoke_u3.py:76`, `smoke_u3_probe.py:90`), and
    `wp9_design.md:473` (pin R-d).
- Pins of the newest-of-any rule: lab `TestGetCoverageRuns` (`fork_eval_test.go:319`). `TestGetCoverageDoneGolden` has
  one run, so it pins the body shape. Prod has no GET pin.
- Web label: the Auto `<option>` reads `data.symbol_map` of the run on display (`index.tsx:164-169`).
- `use-corpus-coverage.ts:63-67` polls every 3 s while its run is `running`. Each TanStack observer owns its own
  interval. `refetchOnWindowFocus` is off app-wide (`web/src/app.tsx:76`).
- `h.Maps` is a nil interface when the probe pool is off (`internal/server/api/fork_eval.go:92`). `Maps.Get`
  (`forkquery/route/probe_cache.go:38-61`) answers from the cache while the worker generation is unchanged. On a miss
  it calls the probe and retries busy answers with doubling backoff until ctx ends. The probe pool has one worker,
  which a running job holds.
- Prod R3 has no `KnowledgebaseService.accessible` check (`coverage_api.py:263-266`); R2 has one (`:218`).

## Defects (two)

1. Server: R3's no-map read returns the newest run of any map, not the map Auto resolves.
2. Web: the Auto label is taken from the run on display, so it is wrong whenever a named map is selected.

Rejected: "the web remembers the map its own Auto start returned". It fails on a fresh load and in the register's
second-tab case, and it duplicates a server decision in client state.

## Change

### Server (R3, lab Go)

A no-map R3 means "Auto", the same as a no-map R2. Both use one resolver with a caller-chosen maps deadline:

- One pure step is shared: `selectAutoMap(ctx, id, maps) (name, reason)`, which runs Detect, then Select. The two
  routes obtain `maps` differently:
  - R2 keeps `Maps.Get` with `forkEvalMapsDeadline` (30 s) and its responses: a Maps error → `refuseNotReady`; a
    Select reason → code 102. Its `h.Jobs == nil` refusal stays first, as today.
  - R3 **never calls the probe** (sol r2 F1). A miss is admitted to the probe queue (queue 2,
    `fork_sidecar_config.go:155`; admission `pool.go:353-386`) and waits for the worker. A request-bound deadline on
    it can take the worker between two job calls, or kill the only worker when it expires mid-call (`process.go:
    243-300`). So R3 reads `SymbolMapsCache.Cached()`, a new exported form of `current()` that is added to the
    `ForkEvalMaps` interface.
  - On a miss, R3 calls `SymbolMapsCache.RefreshAsync()` (new) and answers not ready:
    - it is single-flight: one in-flight refresh at most;
    - it is detached from the request, on the pool's lifetime context, bounded by the probe start-up budget, like
      `Runner.gate`;
    - so at most one extra probe frame is queued per cache generation. The frame is cheap: `symbol_maps` is computed
      when the worker starts (`canonical_probe.py:150-165`).
  - Why the refresh is needed: without it, a worker restart during a job would leave Auto "not ready" until the next
    start, because only R2 and `Runner.gate` fill the cache.
- R3 with no `symbol_map`, answers (all code 0):
  - **resolved, run exists:** the body is unchanged: the run's fields, including `symbol_map`;
  - **resolved, no run** (no coverage group, or a group without that key): `{"status":"none","symbol_map":name}`;
  - **not resolved:** `{"status":"none","auto_error":reason}`;
  - **probe pool off** (`h.Maps == nil`, which lasts for the process's life, together with `h.Jobs`):
    `{"status":"none","auto_error":refuseProbe}`. It is permanent, so there is no `auto_ready` and no polling (sol r2
    F4).
  - **cache miss:** `{"status":"none","auto_error":refuseNotReady,"auto_ready":false}`. This is the one transient
    answer, and the web keeps polling on it until the refresh fills the cache.
  - The newest-of-any branch and its comment are deleted, with no fallback.
- R3 with `symbol_map`: unchanged, and it never touches Maps or Detect.
- Permissions: R3 stays `OperationRead`. The resolved name comes from data a reader can already read.
- The comment at `fork_eval.go:279-280` is rewritten for the new contract.

### Server (prod port note)

- Prod resolves over the filesystem maps, so it has no not-ready answer.
- Prod's GET gains the `KnowledgebaseService.accessible` check that its POST has, placed before the resolver runs,
  with a denial pin. Without it the resolver would reveal another tenant's dataset domain to any logged-in user who
  knows the id.

### Web (lab `corpus-gaps/`; prod the same)

- `useCorpusCoverage(datasetId, symbolMap, { enabled = true, poll = true })`:
  - `refetchInterval` returns `CoveragePollMs` when `poll` and (`status === 'running'` or `auto_ready === false`),
    else false;
  - a start's `onSuccess` invalidates the prefix `['corpusCoverage', datasetId]`. That refetches every active key:
    the Auto key always, and the named key only while a map is selected. A pending refetch is cancelled only when the
    query already has data (`query.ts:397`). A start that finishes during the very first Auto GET can therefore
    reuse that GET. The next poll or refetch corrects it. Accepted; recorded by sol r2 F3.
  - `CoverageResult` gains `auto_error?: string` and `auto_ready?: boolean`;
  - the doc comment says "empty `symbolMap` = the map Auto resolves".
- `index.tsx`, one polling observer per key:
  - `auto = useCorpusCoverage(id, '', { poll: selectedMap === '' })`, always mounted, for the label;
  - `named = useCorpusCoverage(id, selectedMap, { enabled: selectedMap !== '' })`;
  - `view = selectedMap ? named : auto`; the button runs `view.run`;
  - the label is "Auto (<auto.data.symbol_map>)" when set, else "Auto (dataset domain)";
  - with Auto selected and `auto_error` set, the page shows the reason in place of the empty state;
  - when `selectedMap` changes to `''`, the page calls `auto.refetch()`. Flipping `poll` alone fetches nothing, so a
    run started elsewhere while a named map was shown would stay hidden (sol r2 F2).
  - Cost: with a named map selected, the Auto hook fetches once and does not poll.
- Locale: no new key. `auto_error` is server text, as R2's refusal is today.

## Pins (one per cell; each mutation-tested)

Go, `fork_eval_test.go`. The fake maps offer `Available` = `KnownDomains` = `[tcm, music]`; the default Detect returns
`[tcm]`, and individual pins override Detect or Maps.

| # | Input | Expected |
|---|---|---|
| G1 | no map; Detect `[tcm]`; runs `tcm`@10, `music`@20 | the `tcm` run |
| G2a | no map; Detect `[music]`; only a `tcm` run | `status:none`, `symbol_map:music` |
| G2b | no map; Detect `[tcm]`; no coverage group | `status:none`, `symbol_map:tcm` |
| G3 | no map; Detect `[]`; a stored `tcm` run | `status:none`, `auto_error` = Select's zero reason; no `auto_ready` |
| G4 | no map; Detect `[tcm, music]`; a stored `tcm` run | `status:none`, `auto_error` names both |
| G5 | no map; `h.Maps == nil`; a stored `tcm` run | `status:none`, `auto_error` = `refuseProbe`, no `auto_ready`; no panic |
| G6 | no map; stateful fake: `Cached()` nil, then filled by its `RefreshAsync()` | first read `auto_ready:false` and exactly one refresh; second read returns the `tcm` run |
| G6b | no map; cache miss; fake counts `Get` calls | R3 never calls `Get`, and two concurrent misses trigger one refresh (single-flight) |
| G6c | `SymbolMapsCache.RefreshAsync` (route package, fake probe) | a cancelled request context does not cancel the refresh; a second call while in flight is a no-op |
| G7 | no map; Detect `[music]`; user-2 owns a `music` run | user-1 `status:none`; user-2 gets its run |
| G8 | named `music` read with an error run (moved from the old case) | `status:error`, `error:"boom"`, `symbol_map:music` |
| G9 | named `tcm` read with `h.Maps == nil` and with a Maps error | the `tcm` run (named reads ignore Maps) |
| G10 | R2 no map with a Maps error | the `refuseNotReady` refusal (refactor guard) |
| G11 | existing R2 pins | green, unchanged |

`TestGetCoverageDoneGolden`: the fake Detect resolves the golden run's map, and the golden bytes stay unchanged.

Mutants:
- restore newest-of-any (fails G1);
- drop `symbol_map` from the no-run answer (fails G2a/G2b);
- fall back to newest-of-any when unresolved, pool off or not ready (fails G3, G4, G5 and G6, each with a stored
  run);
- drop `auto_ready` on a miss (fails G6);
- call `Maps.Get` from R3 (fails G6b);
- remove the single-flight guard (fails G6b and G6c);
- bind the refresh to the request context (fails G6c);
- let named reads call Maps (fails G9).

Web, `corpus-gaps.test.tsx`:

| # | Input | Expected |
|---|---|---|
| W1 | `music` selected; Auto read answers `tcm`; `music` run shown | option "Auto (tcm)" and the `music` buckets (two-tab case) |
| W2 | Auto read `status:none`, `symbol_map:tcm` | "Auto (tcm)", empty state |
| W3 | Auto read with `auto_error` (resolved=false) | reason shown, no buckets, no further polling |
| W4 | Auto read `auto_ready:false`, then the `tcm` run | keeps polling; then shows the run |
| W5 | Auto selected, run `running` | the `''` query has exactly one observer with a live `refetchInterval` (observer state, not a GET count) |
| W6 | `music` selected and running; Auto run running | only the `music` observer has a live interval |
| W7a | a named start succeeds while `music` is selected | the Auto and `music` keys both refetch |
| W7b | an Auto start succeeds | the Auto key refetches |
| W8 | `music` selected; an Auto run starts elsewhere; switch to Auto | the Auto key refetches and shows the run |

## Gates

- `bash build.sh --test ./internal/handler/...`
- web Jest for `corpus-gaps` and `services`, then the full Jest run; `tsc` count unchanged.
- The binary's `--api` help.
- Live lab smoke on a throwaway dataset with `symbol_domain` set:
  - an Auto read before any run answers its map;
  - a named run of another map, started from a second client, leaves Auto's view and label on its own map;
  - the named view shows the picked map's run.
- Review: sol on the diff, plus one narrow astra pass on the `RefreshAsync` single-flight and its lifetime
  (concurrency).

## Out of scope (recorded)

- Select's zero-candidate text still says "name the dataset after a map", although dataset-name matching was removed
  (`symbols.go:142`). It is pre-existing and shared with R2, so it goes to the register.
- A Detect meta read error surfaces as Select's zero reason, which points the user at configuration. Pre-existing in
  R2 as well; same register note.
- The start mutation's `onSuccess` also fires on an HTTP-200 refusal (code 102). Pre-existing; the only effect is a
  harmless refetch.
- Recorded smoke outputs and `wp9_design.md` R-d stay as historical evidence. The design is the new contract's record.
- R2's 30 s `Maps.Get` runs in the request context, so a cancelled or late start can kill the probe worker the same way
  (sol r2). Pre-existing and rare, because R2 runs only on a click; it goes to the register.

## Rollout

1. Send this design to the prod session, with the prod port note.
2. Implement in a lab worktree after prod's answer.
3. Update the register: RC-233's lab status and the out-of-scope notes; prod's fix is tracked by prod.
