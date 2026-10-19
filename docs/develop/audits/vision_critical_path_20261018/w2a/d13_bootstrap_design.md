# D13 — operator symbol maps through the sidecar boundary (design, 2026-10-19)

## Hard facts (verified this session)

- Production `ragflow_test` sets `RAGFLOW_SYMBOL_MAP_PATHS=/config/symbol_maps` (PID 1 environ). Its loader
  (`rag/utils/symbol_lexicon.py` `_iter_symbol_map_paths`, vendored at the same lines 1063-1089) enumerates, in
  order: the four vendored defaults under `<project base>/rag/res/symbol_maps` (astrology 5bfdcc70…, chemistry
  ae3d5041…, homeopathy 57199d8a…, math 41154ad5…), then all seven `/config/symbol_maps/*.json` (astrology
  5bfdcc70…, chemistry ae3d5041…, homeopathy d514c528…, math 6822eaf0…, music 13e4ec79…, tarot 36d63a23…,
  tcm 8d6ec5a6…). `add_domain` (symbol_lexicon.py:356-368) overlays a repeated stem (`extend`), it does not replace.
- The lab's vendored defaults (`.runtime/vision/rag-res/symbol_maps`, mounted at `/lab-assets/rag/res`) carry the
  same four hashes as production's defaults.
- Copied 2026-10-19: the seven production `*.json` (no `.bak`) from `/home/jo/rf/config/ragflow/symbol_maps` (the
  operator origin, hashes identical to production's mount) to `/home/jo/rf/config_go/symbol_maps` (files 0444, dir
  0555), sha256 in `/home/jo/rf/config_go/symbol_maps.sha256`. **Deviation from D13's text (three maps):** three
  would not reproduce production's lexicon (homeopathy and math overlays differ from the defaults, astrology and
  chemistry overlays are identical); seven gives production's exact load set and order. Operator may trim.
- `docker/compose.go-app.yml` api now mounts it read-only at `/config/symbol_maps` (api + admin recreated
  2026-10-19 20:2x UTC, no ingestion RUNNING). The ingestor is not mounted (D13: ledger item).
- **The mount is inert today:** `canonical_bootstrap.isolate()` does `os.environ.clear()` and sets a fixed
  environment (`canonical_bootstrap.py:214-224`), so `fork_sidecar.env` never reaches the loader; and the audit
  hook's `open` rule (`canonical_bootstrap.py:129-143`) admits only its roots, the fixed paths and `_MODE_READS`
  (`QUERY_READS` = the rerank key). A read of `/config/symbol_maps/*.json` raises `SideEffectDenied`
  (`BaseException`), which `get_symbol_lexicon`'s `except Exception` does not catch: the worker dies.
  `fork_sidecar.env` was set and reverted (backup `service_conf.go-lab.yaml.bak-20261019-pre-d13`); it stays `[]`.
- Consumers of the lexicon in the vendored fork: `rag/nlp/search.py`, `api/db/services/vision_pipeline.py`,
  `dialog_service.py` (1417-1548), `symbol_recognizer.py`, `symbol_classifier.py`, graphrag extractors,
  `visual_graph_harvest.py`, `evaluation_api.py`, `coverage_api.py`. `get_symbol_lexicon` is `lru_cache(maxsize=1)`:
  a long-lived worker keeps the lexicon it first built.
- `isolate()` callers: `canonical.py:382` (index), `:393` (plan), `:419` (canonical), `canonical_query.py:711`,
  `canonical_validate.py:365`, `canonical_admit.py:156`, plus the test drivers. Modes in the api container: query,
  validate, admit. Modes in the ingestor container: canonical, index, plan.

## Change (canonical_bootstrap.py only)

1. `SYMBOL_MAPS = Path("/config/symbol_maps")`, the fixed lab path (production's own path).
2. In `isolate()`, after the mountinfo read: if `SYMBOL_MAPS` is a mount point, it must be `ro` (else
   `BoundaryError("readonly_mounts_required")`, the existing error). The admitted set is
   `frozenset(p.resolve() for p in sorted(SYMBOL_MAPS.glob("*.json")))`, computed before the hook is installed,
   exactly the loader's own enumeration of a directory entry.
3. In the fixed `os.environ.update(...)`: `RAGFLOW_SYMBOL_MAP_PATHS="/config/symbol_maps"` only when the mount is
   present; absent otherwise (unchanged environment).
4. `_MODE_READS = (QUERY_READS if mode == QUERY_MODE else frozenset()) | symbol_map_reads`. Mode-independent,
   mount-gated: one path for query now, the W2a answer mode later and the ingestor once the ledger item mounts it.
   The ingestor container has no mount, so canonical/index/plan see no change (empty set, no env key).

Chosen seam: exact paths in `_MODE_READS`, not a new prefix root, so only the enumerated files are readable (no
`.bak`, no file added later). A file added to the host directory after a worker starts is denied, not loaded —
same as production's `lru_cache` keeping its first lexicon, except it dies instead of ignoring; the host dir is
0555 and changes only by an operator step that recreates the api.

## Pins (one per cell)

| Cell | Pin |
|---|---|
| mount present, ro | env has `RAGFLOW_SYMBOL_MAP_PATHS`; each `*.json` in `_MODE_READS`; opening one passes the hook |
| mount present, ro, non-json neighbour (`x.json.bak`) | open denied `file_read_denied` |
| mount present, rw | `BoundaryError("readonly_mounts_required")` |
| mount absent | no env key; `_MODE_READS` equals today's per mode (query: rerank key only) |
| mode ≠ query with mount | symbol files admitted, rerank key still denied |

Mutation checks: drop the `_MODE_READS` union (pin 1 fails `file_read_denied`); drop the env line (pin 1 fails);
drop the ro check (pin 3 fails). Tests follow `test_canonical_query.py:389-396` (patch `_MODE_READS`), plus one
subprocess run of `isolate()` with a fake mountinfo if the existing tests already do that (to be checked by the
implementer; otherwise the mount check is factored into a helper taking the parsed mounts).

## Observable after deploy

1. Ingestion RUNNING = 0 immediately before the edit (sidecar is live-mounted); api + admin recreated after it
   (long-lived workers, `lru_cache`).
2. In the api container: `/lab-python/bin/python` run from `/sidecar` that calls `isolate("query")` and then
   `get_symbol_lexicon()`: prints the loaded domains (expect astrology, chemistry, homeopathy, math, music, tarot,
   tcm) and the tcm domain's symbol count, against the same probe in production (read-only, under `timeout`).
3. One retrieval smoke per test dataset through the Go API; scan api/ingestor logs for
   `byte drift|traceback|panic|file_read_denied|side_effect_denied|Failed to load symbol map` and worker restarts.

## Consequences recorded

- Q1-e retrieval records (taken without operator maps) are no longer the lab's current retrieval behaviour on
  symbol-bearing queries: ledger note next to the recorded deviation (`q1e_driver.py:1425`).
- The ingestor keeps vendored defaults until it is mounted: ledger item; chunks ingested so far were built without
  the operator overlays (as with every lab ingest to date).

## Review r1 → this version (`review_d13_r1.md`, Codex gpt-6-astra + reviewer: mechanism approved, scope REWORK)

Every finding verified by the main agent; findings 1-6 accepted. The change no longer lands on its own: it is part
of the answer-mode slice (`canonical_answer.py`, W2a step 0), which supersedes "Change" items 1-4 and the
"Consequences" above where they differ.

- **#1 (verified: `canonical_query.py:581-600` passes no `symbol_domains`; `search.py:1374` returns before
  `get_symbol_lexicon`; `chunk_api.py` the same).** Query mode never reads the lexicon, so D13 changes no
  retrieval output and Q1-e is unaffected (the Q1-e consequence is withdrawn). The only consumer on the W2a path is
  the chat path (`dialog_service.py:1417` → `:1531`): the answer mode.
- **#2.** Admission is per mode: `answer` only (a new `ANSWER_READS`-style set alongside `QUERY_READS`); query,
  validate, admit and the ingestor modes are unchanged, so VALIDATE.md/ADMIT.md/QUERY.md stay true.
- **#3.** The env key is set by subscript after `os.environ.update(...)`, only in answer mode with the mount
  present, so the AST pin `test_q1e_prod.py:883-893` keeps comparing the fixed keywords; `ISOLATION_ENV` is not
  extended. `q1e_driver.py:1425-1426`'s `ENV_NOT_MIRRORED` reason text is rewritten (the retrieval route does not
  read the lexicon), its decision body untouched (mutant B26).
- **#4.** A pure helper `_symbol_map_reads(mountinfo_text, root)` → `(env, reads)` carries the logic, pinned per cell
  (mount absent; ro with json files; ro with none; rw → `BoundaryError`; `.bak` neighbour; symlinked or non-regular
  entry → `BoundaryError`). Plus one lab-image subprocess test per mode set (answer with and without the mount;
  query) that checks the real `os.environ` and `_MODE_READS` after `isolate()`, unpatched; the three mutations
  re-run against those. A file added after isolation is denied (`file_read_denied`): pinned.
- **#5.** Observable: answer mode's ready-frame provenance lists the admitted map names + sha256, compared with
  `/home/jo/rf/config_go/symbol_maps.sha256`; the behavioural check is step 0 itself (TCM turns with the dialog's
  `symbol_domain`), and the recorder notes whether `get_flatted_meta_by_kbs` (S33) is reached.
- **#6.** Each admitted entry must be a regular file whose resolved path stays inside `/config/symbol_maps`.

State: the api's read-only mount stays (the answer mode will run there); it is inert until the answer mode exists.
