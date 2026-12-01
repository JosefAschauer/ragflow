# Upstream delta report, 2026-12-01: design (r2)

Item 2 of the go-live-first order (`handover_20261201b_lab_next.md`). Read-only: no merge, no code change.

## Hard facts (lead, this session)

- `git fetch origin` 2026-12-01: `origin/main` = `f4ffbe063` (2026-12-01 22:40 +0800), **555 non-merge commits** past
  `v1.0.0` (0 merge commits; 526 dated November, 29 December). No GA tag after `v1.0.0`, only `dev-2026120x-n` tags.
- Base verified: `git merge-base HEAD origin/main` = `db1cd5929` = `v1.0.0^{commit}`, and `v1.0.0` is an ancestor of
  `origin/main`. Two-dot diffs from `v1.0.0` are therefore correct for both sides.
- `v1.0.0..origin/main`: 2,998 files, +216,685/-52,555.
- Files changed on both sides since `v1.0.0` (lab `v1.0.0..HEAD` ∩ upstream): 244 (`both.txt`).
- `map_units.py` assigns every changed file to one unit by the first matching path rule, and every commit to each unit
  one of its files maps to. Run on `f4ffbe063`: residual 0 files.

  | Unit | Commits | Files | Overlap files |
  |---|---|---|---|
  | OUT (web, agent, agentic_rag, cli, channels, harness, desktop, compile pipelines, non-Qdrant engines, docs) | 374 | 1,738 | 99 |
  | U1 parsers | 120 | 446 | 6 |
  | U2 connector sync | 25 | 64 | 4 |
  | U3 chat, API-token surface, users/tenants, model providers | 125 | 210 | 31 |
  | U4 deployment, server, admin, entity/schema, DAO infrastructure, storage, common | 190 | 351 | 42 |
  | U5 ingestion core, engine (Qdrant, shared), documents, datasets, chunks, files | 126 | 262 | 62 |

  Outputs: `commits_<unit>.tsv` (sha, date, files in unit, overlap files, subject), `files_<unit>.txt`.
- CodeGraph and Serena index the **lab tree only**. The upstream side is read with `git show origin/main:<path>` and
  `git show <sha> -- <path>`; nothing is checked out.
- Already found: `753c8f94e` (2026-12-01, "ee-sync: make wiki page version history an enterprise-only feature")
  deletes the file-commit feature from the community tree: `internal/service/file/file_commit*.go`,
  `internal/handler/file_commit.go`, `internal/dao/file_commit.go`, `internal/entity/file_commit.go` and their routes
  (`router.go`, `-49`). RC-157's caller `collectAllFilesRecursive` and the lab's RC-153 commit guards live there. The
  DAO query `ListFolderByParentID` is unchanged on `origin/main` (still no `id != parent_id`).
- Register: 39 open rows carry `upstream=yes` (`register_triage_20261201/table.md`). `register_paths.tsv` resolves the
  paths each row cites and counts upstream commits per path in code. About half cite only `vision_sidecar/` code,
  which upstream does not carry.

## Question

Per go-live package (P-PARSERS, P-SYNC, P-RFCHAT, P-XLANG, P-DEPLOY; P-RC267 is vendored Python and out of upstream
scope):
1. Which upstream commits since `v1.0.0` touch code the package will write or call?
2. Do they overlap lab-changed files, or replace the lab's approach?
3. Verdict, assigned by the lead from the unit facts: **QUIET** (no relevant upstream change), **ABSORB** (changes
   are additive or small; start now, take them at the next merge), or **WAIT/ADOPT** (upstream is rewriting the
   scope; port or wait for the next GA tag before writing code there). Each verdict cites commits.

Per open `upstream=yes` row:
- **Go-lab rows:** whether `origin/main` replaces, changes or leaves untouched the defective symbol. "Replaces" makes
  a D candidate, recorded only, not applied to the register in this item.
- **Vendored rows:** N/A unless the go-live package would move the path to Go code; then name that Go counterpart and
  whether upstream changed it.

## Units (explorers report facts; the lead assigns verdicts; merge in code)

| Unit | Input | Output | Failure state |
|---|---|---|---|
| U1 P-PARSERS | `commits_U1_PARSERS.tsv` | `u1.jsonl`, one line per commit | commits not read are listed with `read:false`; the merge check fails on any missing sha |
| U2 P-SYNC | `commits_U2_SYNC.tsv` | `u2.jsonl` | same |
| U3 P-RFCHAT + P-XLANG | `commits_U3_CHAT.tsv` | `u3.jsonl` | same |
| U4 P-DEPLOY + schema | `commits_U4_DEPLOY.tsv` | `u4.jsonl` | same |
| U5 ingestion core | `commits_U5_INGEST.tsv` | `u5.jsonl` | same |
| U6 register rows | `register_paths.tsv` rows whose Go path changed upstream (RC-68, 99, 100, 104, 122, 157, 181, 183, 331, 334, 339, 349) | `u6.jsonl`, one line per row | row not settled: `verdict: UNSETTLED` with what is missing |

Per-commit line: `{"sha", "unit", "read": true|false, "files_in_unit", "symbols": [changed exported funcs, types, routes,
columns], "kind": "feature|fix|refactor|delete|move-to-ee|test|deps|docs", "lab_overlap": [files], "lab_conflict":
"none|textual|semantic", "package_effect": "<≤300 chars: what it means for the package that writes this code>"}`.
`merge.py` checks every sha of every unit's TSV appears exactly once in its JSONL.

Out of scope: agent, web UI, compile pipelines (WP2), non-Qdrant engines. The 99 web/agent overlap files are a merge
cost, counted but not read.

## Review

One sol (TIER regular) round on this design, scoped to unit coverage. One round on the merged report, cap two.

## Review r1 (sol, REVISE) and how it was applied (r2)

`review_design_r1.md`. All nine findings were verified by the lead and applied; the table and unit counts above are
r1 figures, superseded by the r2 run below.
- F1-F5, F9 (mapping): `map_units.py` r2 puts the migration chain and seeds first, startup-reached files
  (knowledge_compile consumer/service/publisher, memory service) in U4, `internal/agent/canvas/` and
  `entity/models/mistral_ocr*` in U1, the syncer sink `service/document/sync_document*`, `server/syncer/` and
  connector-credential files in U2, anchors the U3 name tokens on name boundaries (no `task` → `ask`), and maps
  `conf/models/`, `conf/llm_factories*` to U3.
- F7 (verdicts by rule): packages are computed in code from path read sets (`PACKAGES` in `map_units.py`), not by the
  explorers. `merge.py` checks the exact (unit, sha) set and the schema, and assigns verdicts by a fixed rule (its
  docstring): UNSETTLED on any unread or unknown row, WAIT/ADOPT on any `replaces_lab_approach: yes`, ABSORB on any
  non-test row, else QUIET. Each (unit, sha) row is scored on its own (report review r2 F3 corrected an earlier "worst value wins" line that
  the code never implemented).
- F8 (stale inputs): `map_units.py` deletes old unit files on every run; the 2 pathless commits (`68fafc4fe`,
  `e22af565f`) are listed in `commit_packages.tsv` as PATHLESS.
- F6 (U6 rows): U6 adds RC-199, RC-288, RC-322, RC-325, RC-341 (their Go counterpart is the P-SYNC sink) and RC-140
  (upstream Mistral-OCR PDF route `e021c2eb4`). Brief: `BRIEF_U6.md`.
- Rows settled in code without a model read (`prep_batches.py`, `code_rows.jsonl`): test/testdata/Markdown-only rows
  and rows that map to no package (merge cost only), 135 rows.

r2 run (`f4ffbe063`): residual 0; units U1 127, U2 31, U3 117, U4 195, U5 128, OUT 369 commits; packages P-PARSERS 158,
P-SYNC 31, P-RFCHAT 125, P-XLANG 65, P-DEPLOY 152 commits. 463 rows go to 9 explorer batches run by 8
explorers (`BRIEF.md`, `batches/`), plus U6. The design was not re-reviewed (cap: the second round goes to the merged report).
