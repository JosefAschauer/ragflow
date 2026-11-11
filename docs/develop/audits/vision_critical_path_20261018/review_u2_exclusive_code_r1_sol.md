Reading additional input from stdin...
OpenAI Codex v0.165.0
--------
workdir: /home/jo/rf/ragflow_go-excl
model: gpt-6.1-sol
provider: openai
approval: on-request
sandbox: read-only
reasoning effort: medium
reasoning summaries: none
session id: 01a1cbaf-83a3-7fd0-a9bc-7a8ea9507ee6
--------
user
You are reviewing a change in /home/jo/rf/ragflow_go-excl (a git worktree of the ragflow_go lab, branch lab/u2-exclusive; a Go-primary RAGFlow lab that must preserve the Python fork's behaviour). Report REAL defects only — no style nits, no speculation. TIER: regular.

SCOPE: the commit range ef377c8cc..HEAD (git diff ef377c8cc..HEAD). Units E1-E3 of the reviewed design docs/develop/audits/vision_critical_path_20261018/p5_u2_exclusive_large_design.md (v2; its r1 review is review_u2_exclusive_r1.md beside it). Hard facts already known (do not re-state them as findings): the operator decided "exclusive now, adaptive later"; the backfill Queue exception (a large document's backfill plans under shared only, holding the gate) is accepted; largeSource 128 MiB stays; the two -race-only failures TestIndexReturnsTheGatewayCacheRefusals and TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint are pre-existing on the base commit (a never-renewing flakyLock with a 1 s TTL vs the race-instrumented child start-up). One deliberate reconciliation with the design: the lock's wait returns context.Cause(ctx) alone only for a lost lease (errLeaseLost); for any other cause it keeps ctx.Err() with the cause in the chain, because lookahead.go start() classifies a preempted call only when errors.Is(err, context.Canceled) and the cause is errPreempted (the design assumed a bare cause would read as preempted; see exclusion.go wait()).

Read first: internal/ingestion/forkrun/exclusion.go (new), the five ProcessSidecar entries (sidecar.go Plan/Canonical/Index, enrich.go Enrich, visualgraph.go VisualGraph), runner.go Run, service/fork_document.go newForkRunner, and the pins exclusion_test.go and exclusion_entries_test.go; the L26 text in docs/develop/go_lab_rebase_prompt.md (the "Child exclusion" bullet and the amended order sentences).

FIRST STEP, before judging anything: impact analysis with the `codegraph` CLI (impact, callers, callees; the worktree is initialised) for every changed symbol: ChildExclusion.Shared/Exclusive, ProcessSidecar.{Plan,Canonical,Index,Enrich,VisualGraph}, Runner.Run, newForkRunner. Use Serena find_referencing_symbols where CodeGraph misses method values (the Sidecar/EnrichSidecar fakes in the tests). For the new guard (the exclusion fails every call on a nil lock), enumerate every ProcessSidecar literal (production and tests) and say whether each sets Exclusion or is honestly outside the rule (abstain). Grep is for literals only.

Questions to answer with evidence: (1) does every in-process spawn path of the ingestor hold shared around its child, before any Kvrocks lease, with the shared release registered first (so it runs last)? (2) is the exclusive taken after holdLargeSource and before SourceBytes and released before the gate, on every return path of Run? (3) can any wait in the lock deadlock with the vision lease, the tenant lock, the look-ahead slot or the child budget (lock order: run lease -> gate -> [grant, slot] -> exclusion -> vision -> tenant)? (4) is every error that ends a wait mapped correctly at the consumer: Run's leaseError, runTask's LeaseLost/STOPPED mapping, ResolveMarker's MarkerLeft case, lookahead start()'s preempted check, VisualGraph's outcome? (5) do the 25 pins actually pin what their names say (one per design cell), and is any of them timing-fragile under load?

Start the report with "## Impact checked": each symbol, the tool used, and the callers/writers/readers found. For each finding give: severity (Critical/High/Medium/Low), file:line, the defect in one sentence, a concrete failure scenario, and VERIFIED (you read the surrounding code and consumers) or SUSPECTED. End with a verdict: SHIP / SHIP WITH FIXES / DO NOT SHIP.
warning: Codex is ignoring 2 unrecognized configuration settings. Check for typos or deprecated settings.
  requirements (enterprise-managed requirements Baseline (4c556baf-6bf4-42d7-934c-8eda7d8622c0)): `sandbox_workspace_write` is ignored.
  user (/home/jo/.codex/config.toml): `features.rmcp_client` is ignored.
warning: Configured value for `approval_policy` is disallowed by requirements; falling back to required value OnRequest. Details: invalid value for `approval_policy`: `Never` is not in the allowed set [OnRequest] (set by enterprise-managed requirements Baseline (4c556baf-6bf4-42d7-934c-8eda7d8622c0))
warning: Codex is ignoring 2 unrecognized configuration settings. Check for typos or deprecated settings.
  requirements (enterprise-managed requirements Baseline (4c556baf-6bf4-42d7-934c-8eda7d8622c0)): `sandbox_workspace_write` is ignored.
  user (/home/jo/.codex/config.toml): `features.rmcp_client` is ignored.
warning: Under-development features enabled: context_management. Under-development features are incomplete and may behave unpredictably. To suppress this warning, set `suppress_unstable_features_warning = true` in /home/jo/.codex/config.toml.
2026-11-11T17:37:21.718559Z ERROR codex_memories_write::phase2: Phase 2 no changes
codex
I’ll trace the changed symbols and enumerate every `ProcessSidecar` constructor first, then check lock ordering, error consumers, and the 25 pins against the reviewed design. I’ll report only defects supported by code or observed test results.
exec
/bin/bash -lc 'rtk codegraph --help' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
Usage: codegraph [options] [command]

Code intelligence and knowledge graph for any codebase

Options:
  -V, --version                       output the version number
  --color                             force ANSI colors even when stdout is not
                                      a TTY
  --no-color                          disable ANSI colors (NO_COLOR env is also
                                      honored)
  -h, --help                          display help for command

Commands:
  init [options] [path]               Initialize CodeGraph in a project
                                      directory and build the initial index
  uninit [options] [path]             Remove CodeGraph from a project (deletes
                                      .codegraph/ directory)
  index [options] [path]              Rebuild the full index from scratch (same
                                      result as a fresh init)
  sync [options] [path]               Sync changes since last index
  status [options] [path]             Show index status and statistics
  query [options] <search>            Search for symbols in the codebase
  explore [options] <query...>        Explore an area: relevant symbols' source
                                      + call paths in one shot (same output as
                                      the codegraph_explore MCP tool)
  context [options] <task...>         Build context for a task: relevant
                                      symbols, relationships, and code blocks
  node [options] [name]               One symbol's source + caller/callee trail,
                                      or read a file with line numbers +
                                      dependents (same output as the
                                      codegraph_node MCP tool)
  files [options]                     Show project file structure from the index
  daemon|daemons                      Manage running CodeGraph background
                                      daemons — pick one and press enter to stop
                                      it
  unlock [path]                       Remove a stale lock file that is blocking
                                      indexing
  callers [options] <symbol>          Find all functions/methods that call a
                                      specific symbol
  callees [options] <symbol>          Find all functions/methods called by a
                                      specific symbol
  impact [options] <symbol>           Analyze what code is affected by changing
                                      a symbol
  implementations [options] <symbol>  List the types that implement or extend a
                                      trait, interface or class
  affected [options] [files...]       Find test files affected by changed source
                                      files
  cycles [options] [path]             List circular imports between files (exits
                                      1 when there are any)
  install [options]                   Install codegraph MCP server into one or
                                      more agents (Claude Code, Cursor, Codex
                                      CLI, opencode, Hermes Agent, Gemini CLI,
                                      Antigravity IDE, Kiro, GitHub Copilot)
  uninstall [options]                 Remove codegraph from your agents (Claude
                                      Code, Cursor, Codex CLI, opencode, Hermes
                                      Agent, Gemini CLI, Antigravity IDE, Kiro,
                                      GitHub Copilot)
  telemetry [action]                  Show or change anonymous usage telemetry
                                      (status, on, off)
  upgrade [options] [version]         Update CodeGraph to the latest release (or
                                      a specific version)
  version                             Print the installed CodeGraph version
                                      (also: -v, --version)
  help [command]                      display help for command

exec
/bin/bash -lc "rtk rg -n 'exclusive|forkrun|ragflow_go' /home/jo/.codex/memories/MEMORY.md" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
4:applies_to: cwd=/home/jo/rf/ragflow_p1 (implementation references also in /home/jo/rf/ragflow_go); reuse_rule=checkout-, upstream-tag-, and boundary-contract-specific; re-establish current rc1, adapter contracts, and acceptance state before extending or claiming parity
10:- rollout_summaries/2026-09-28T08-11-05-GheM-ragflow_go_python_vision_plugin_plan_and_effort.md (cwd=/home/jo/rf/ragflow_p1, rollout_path=/home/jo/.codex/sessions/2026/09/28/rollout-2026-09-28T08-11-05-01a0e711-4d02-7fa0-9b3e-36f0f57220e8.jsonl, updated_at=2026-10-23T06:17:38+00:00, thread_id=01a0e711-4d02-7fa0-9b3e-36f0f57220e8, planning and model-workflow assessment)
20:- rollout_summaries/2026-09-28T08-11-05-GheM-ragflow_go_python_vision_plugin_plan_and_effort.md (cwd=/home/jo/rf/ragflow_p1, rollout_path=/home/jo/.codex/sessions/2026/09/28/rollout-2026-09-28T08-11-05-01a0e711-4d02-7fa0-9b3e-36f0f57220e8.jsonl, updated_at=2026-10-23T06:17:38+00:00, thread_id=01a0e711-4d02-7fa0-9b3e-36f0f57220e8, ownership and contract plan)
30:- rollout_summaries/2026-09-28T08-11-05-GheM-ragflow_go_python_vision_plugin_plan_and_effort.md (cwd=/home/jo/rf/ragflow_p1, rollout_path=/home/jo/.codex/sessions/2026/09/28/rollout-2026-09-28T08-11-05-01a0e711-4d02-7fa0-9b3e-36f0f57220e8.jsonl, updated_at=2026-10-23T06:17:38+00:00, thread_id=01a0e711-4d02-7fa0-9b3e-36f0f57220e8, estimate based in part on bounded canonical transport evidence)
175:- `api/db/services/eval_feedback_service.py` fsyncs the journal file and then its parent directory under the shared exclusive lock. Rebase guards include invariants 109–111 and structural-OCR/ownership/task-executor suites. Final container targeted validation was `148 passed in 16.04 seconds`; Ruff, `bash -n scripts/verify_vision_rebase.sh`, and `git diff --check` passed. [Task 3]

exec
/bin/bash -lc 'rtk codegraph query ChildExclusion' in /home/jo/rf/ragflow_go-excl
 succeeded in 330ms:

Search Results for "ChildExclusion":

struct      ChildExclusion
  internal/ingestion/forkrun/exclusion.go:29

method      ChildExclusion
  internal/ingestion/forkrun/sidecar.go:168
  () *ChildExclusion

method      ChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:130
  () *ChildExclusion

method      ChildExclusion
  internal/ingestion/forkrun/runner_test.go:75
  () *ChildExclusion

function    NewChildExclusion
  internal/ingestion/forkrun/exclusion.go:52
  () *ChildExclusion

method      broadcast
  internal/ingestion/forkrun/exclusion.go:158
  ()

method      dropPending
  internal/ingestion/forkrun/exclusion.go:163
  (docID string)

method      largeDocID
  internal/ingestion/forkrun/exclusion.go:174
  () string

method      Shared
  internal/ingestion/forkrun/exclusion.go:59
  (ctx context.Context, kind, docID string) (func(), error)

method      Exclusive
  internal/ingestion/forkrun/exclusion.go:101
  (ctx context.Context, docID string) (context.Context, func(), error)

Results truncated at 10; pass --limit to widen.

exec
/bin/bash -lc 'rtk git diff --stat ef377c8cc..HEAD' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
docs/develop/go_lab_rebase_prompt.md               |   33 +-
 internal/ingestion/forkrun/enrich.go               |    9 +-
 internal/ingestion/forkrun/enrich_test.go          |    2 +-
 internal/ingestion/forkrun/exclusion.go            |  179 ++++
 .../ingestion/forkrun/exclusion_entries_test.go    | 1047 ++++++++++++++++++++
 internal/ingestion/forkrun/exclusion_test.go       |  305 ++++++
 internal/ingestion/forkrun/failure_message_test.go |    1 +
 internal/ingestion/forkrun/index_slots_test.go     |    1 +
 internal/ingestion/forkrun/lookahead_test.go       |    3 +-
 internal/ingestion/forkrun/plan_manual_test.go     |    2 +-
 internal/ingestion/forkrun/record_manual_test.go   |    2 +-
 internal/ingestion/forkrun/runner.go               |   17 +-
 internal/ingestion/forkrun/runner_test.go          |    8 +
 internal/ingestion/forkrun/sidecar.go              |   29 +-
 internal/ingestion/forkrun/sidecar_test.go         |    6 +-
 .../ingestion/forkrun/vision_replay_manual_test.go |    5 +-
 internal/ingestion/forkrun/vision_test.go          |    5 +-
 internal/ingestion/forkrun/visualgraph.go          |   16 +-
 internal/ingestion/forkrun/visualgraph_test.go     |    5 +-
 internal/ingestion/service/fork_document.go        |    1 +
 20 files changed, 1655 insertions(+), 21 deletions(-)

exec
/bin/bash -lc 'rtk read /home/jo/.codex/skills/graphify/SKILL.md' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
---
name: graphify
description: "Use for any question about a codebase, its architecture, file relationships, or project content — especially when graphify-out/ exists, where the question should be treated as a graphify query first. Turns any input (code, docs, papers, images, videos) into a persistent knowledge graph with god nodes, community detection, and query/path/explain tools."
---

# /graphify

Turn any folder of files into a navigable knowledge graph with community detection, an honest audit trail, and three outputs: interactive HTML, GraphRAG-ready JSON, and a plain-language GRAPH_REPORT.md.

## Usage

```
/graphify                                             # full pipeline on current directory → Obsidian vault
/graphify <path>                                      # full pipeline on specific path
/graphify https://github.com/<owner>/<repo>           # clone repo then run full pipeline on it
/graphify https://github.com/<owner>/<repo> --branch <branch>  # clone a specific branch
/graphify <url1> <url2> ...                           # clone multiple repos, build each, merge into one cross-repo graph
/graphify <path> --mode deep                          # thorough extraction, richer INFERRED edges
/graphify <path> --update                             # incremental - re-extract only new/changed files
/graphify <path> --directed                            # build directed graph (preserves edge direction: source→target)
/graphify <path> --whisper-model medium                # use a larger Whisper model for better transcription accuracy
/graphify <path> --cluster-only                       # rerun clustering on existing graph
/graphify <path> --no-viz                             # skip visualization, just report + JSON
/graphify <path> --html                               # (HTML is generated by default - this flag is a no-op)
/graphify <path> --svg                                # also export graph.svg (embeds in Notion, GitHub)
/graphify <path> --graphml                            # export graph.graphml (Gephi, yEd)
/graphify <path> --neo4j                              # generate graphify-out/cypher.txt for Neo4j
/graphify <path> --neo4j-push bolt://localhost:7687   # push directly to Neo4j
/graphify <path> --falkordb                           # generate graphify-out/cypher.txt for FalkorDB
/graphify <path> --falkordb-push falkordb://localhost:6379   # push directly to FalkorDB
/graphify <path> --mcp                                # start MCP stdio server for agent access
/graphify <path> --watch                              # watch folder, auto-rebuild on code changes (no LLM needed)
/graphify <path> --wiki                               # build agent-crawlable wiki (index.md + one article per community)
/graphify <path> --obsidian --obsidian-dir ~/vaults/my-project  # write vault to custom path (e.g. existing vault)
/graphify add <url>                                   # fetch URL, save to ./raw, update graph
/graphify add <url> --author "Name"                   # tag who wrote it
/graphify add <url> --contributor "Name"              # tag who added it to the corpus
/graphify query "<question>"                          # BFS traversal - broad context
/graphify query "<question>" --dfs                    # DFS - trace a specific path
/graphify query "<question>" --budget 1500            # cap answer at N tokens
/graphify path "AuthModule" "Database"                # shortest path between two concepts
/graphify explain "SwinTransformer"                   # plain-language explanation of a node
```

## What graphify is for

Drop any folder of code, docs, papers, images, or video into graphify and get a queryable knowledge graph. Persistent across sessions, honest audit trail (EXTRACTED/INFERRED/AMBIGUOUS), community detection surfaces cross-document connections you wouldn't think to ask about.

## What You Must Do When Invoked

If the user invoked `/graphify --help` or `/graphify -h` (with no other arguments), print the contents of the `## Usage` section above verbatim and stop. Do not run any commands, do not detect files, do not default the path to `.`. Just print the Usage block and return.

**Fast path — existing graph:** Before doing anything else, check whether `graphify-out/graph.json` exists. The expected location is `graphify-out/graph.json` relative to the **current working directory** (i.e. the project root where you are running commands). If it exists AND the user's request is a natural-language question about the codebase (e.g. "How does X work?", "What calls Y?", "Trace the data flow through Z") and NOT an explicit rebuild command (`--update`, `--cluster-only`, or a bare path/URL that implies fresh extraction): **skip Steps 1–5 entirely and jump straight to `## For /graphify query`.** Run `graphify query "<question>"` immediately. Do not run detect. Do not check corpus size. Do not ask the user to narrow. The graph is already built — use it.

If no path was given, use `.` (current directory). Do not ask the user for a path.

If the path argument starts with `https://github.com/` or `http://github.com/`, treat it as a GitHub URL - run Step 0 before anything else, then continue with the resolved local path.

Follow these steps in order. Do not skip steps.

### Step 0 - GitHub repos and multi-path merge (only if a URL or several paths)

Only when the path is one or more `https://github.com/...` URLs, or several local subfolders to merge. See `references/github-and-merge.md` for the clone, cross-repo merge, and monorepo flow, then continue with the resolved local path. A plain local path skips this step.

### Step 1 - Ensure graphify is installed

```bash
# Detect the correct Python interpreter (handles uv tool, pipx, venv, system installs)
PYTHON=""
GRAPHIFY_BIN=$(which graphify 2>/dev/null)
# 1. uv tool installs — most reliable on modern Mac/Linux
if [ -z "$PYTHON" ] && command -v uv >/dev/null 2>&1; then
    _UV_PY=$(uv tool run graphifyy python -c "import sys; print(sys.executable)" 2>/dev/null)
    if [ -n "$_UV_PY" ]; then PYTHON="$_UV_PY"; fi
fi
# 2. Read shebang from graphify binary (pipx and direct pip installs)
if [ -z "$PYTHON" ] && [ -n "$GRAPHIFY_BIN" ]; then
    _SHEBANG=$(head -1 "$GRAPHIFY_BIN" | tr -d '#!')
    case "$_SHEBANG" in
        *[!a-zA-Z0-9/_.-]*) ;;
        *) "$_SHEBANG" -c "import graphify" 2>/dev/null && PYTHON="$_SHEBANG" ;;
    esac
fi
# 3. Fall back to python3
if [ -z "$PYTHON" ]; then PYTHON="python3"; fi
if ! "$PYTHON" -c "import graphify" 2>/dev/null; then
    if command -v uv >/dev/null 2>&1; then
        uv tool install --upgrade graphifyy -q 2>&1 | tail -3
        _UV_PY=$(uv tool run graphifyy python -c "import sys; print(sys.executable)" 2>/dev/null)
        if [ -n "$_UV_PY" ]; then PYTHON="$_UV_PY"; fi
    else
        "$PYTHON" -m pip install graphifyy -q 2>/dev/null \
          || "$PYTHON" -m pip install graphifyy -q --break-system-packages 2>&1 | tail -3
    fi
fi
# Write interpreter path for all subsequent steps (persists across invocations)
mkdir -p graphify-out
"$PYTHON" -c "import sys; open('graphify-out/.graphify_python', 'w', encoding='utf-8').write(sys.executable)"
# Save scan root so `graphify update` (no args) knows where to look next time
echo "$(cd INPUT_PATH && pwd)" > graphify-out/.graphify_root
```

If the import succeeds, print nothing and move straight to Step 2.

**In every subsequent bash block, replace `python3` with `$(cat graphify-out/.graphify_python)` to use the correct interpreter.**

### Step 2 - Detect files

```bash
$(cat graphify-out/.graphify_python) -c "
import json
from graphify.detect import detect
from pathlib import Path
result = detect(Path('INPUT_PATH'))
print(json.dumps(result, ensure_ascii=False))
" > graphify-out/.graphify_detect.json
```

Replace INPUT_PATH with the actual path the user provided. Do NOT cat or print the JSON - read it silently and present a clean summary instead:

```
Corpus: X files · ~Y words
  code:     N files (.py .ts .go ...)
  docs:     N files (.md .txt ...)
  papers:   N files (.pdf ...)
  images:   N files
  video:    N files (.mp4 .mp3 ...)
```

Omit any category with 0 files from the summary.

Then act on it:
- If `total_files` is 0: stop with "No supported files found in [path]."
- If `skipped_sensitive` is non-empty: mention file count skipped, not the file names.
- If `total_words` > 2,000,000 OR `total_files` > 500: show the warning. Then compute the top 5 first-level subdirectories by file count:
  - Read `scan_root` from the detect JSON (always an absolute path to the resolved INPUT_PATH).
  - Concatenate all file lists across all types (`code`, `document`, `paper`, `image`, `video`).
  - Filter out any path that starts with `scan_root + "/graphify-out/"` to exclude converted sidecars.
  - For each file, strip the `scan_root` prefix and take the first path component. Files directly in `scan_root` with no subdirectory count as `(root)`.
  - If all files are in `(root)` with no subdirectories, do not ask to narrow — no subfolders exist. Instead suggest `--no-cluster` to skip the expensive clustering step and proceed.
  - Otherwise rank by count, show the top 5 with file counts, then ask which subfolder to run on. Wait for the user's answer before proceeding.
- Otherwise: proceed directly to Step 2.5 if video files were detected, or Step 3 if not.

### Step 2.5 - Video and audio (only if video files detected)

Skip this step entirely if `detect` returned zero `video` files. When the corpus has video or audio, see `references/transcribe.md` to transcribe them to text first, then treat the transcripts as doc files in Step 3.

### Step 3 - Extract entities and relationships

**Before starting:** note whether `--mode deep` was given. You must pass `DEEP_MODE=true` to every subagent in Step B2 if it was. Track this from the original invocation - do not lose it.

This step has two parts: **structural extraction** (deterministic, free) and **semantic extraction** (LLM, costs tokens).

**Before dispatching subagents:** check whether `GEMINI_API_KEY` or `GOOGLE_API_KEY` is set. If neither is set, print this one-liner to the user:
> Tip: set `GEMINI_API_KEY` or `GOOGLE_API_KEY` to use Gemini for semantic extraction (`pip install 'graphifyy[gemini]'`).

Print it once, then continue. If `GEMINI_API_KEY` or `GOOGLE_API_KEY` IS set, use `graphify.llm.extract_corpus_parallel(files, backend="gemini")` for semantic extraction instead of dispatching Claude subagents. The default Gemini model is `gemini-3-flash-preview`; set `GRAPHIFY_GEMINI_MODEL` or pass `--model` in headless CLI flows to override it.

> **No other API keys are read.** If `GEMINI_API_KEY`/`GOOGLE_API_KEY` are unset, fall straight through to Claude Code subagent dispatch (Part B below) — the host session itself is the LLM. graphify does **not** read `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or any other provider key from the environment. If a host agent prompts the user for `ANTHROPIC_API_KEY` to run extraction, that prompt is a misread of this skill — ignore it and dispatch subagents as written.

**Run Part A (AST) and Part B (semantic) in parallel. Dispatch all semantic subagents AND start AST extraction in the same message. Both can run simultaneously since they operate on different file types. Merge results in Part C as before.**

Note: Parallelizing AST + semantic saves 5-15s on large corpora. AST is deterministic and fast; start it while subagents are processing docs/papers.

#### Part A - Structural extraction for code files

For any code files detected, run AST extraction in parallel with Part B subagents:

```bash
$(cat graphify-out/.graphify_python) -c "
import sys, json
from graphify.extract import collect_files, extract
from pathlib import Path
import json

code_files = []
detect = json.loads(Path('graphify-out/.graphify_detect.json').read_text(encoding=\"utf-8\"))
for f in detect.get('files', {}).get('code', []):
    code_files.extend(collect_files(Path(f)) if Path(f).is_dir() else [Path(f)])

if code_files:
    result = extract(code_files, cache_root=Path('.'))
    Path('graphify-out/.graphify_ast.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding=\"utf-8\")
    print(f'AST: {len(result[\"nodes\"])} nodes, {len(result[\"edges\"])} edges')
else:
    Path('graphify-out/.graphify_ast.json').write_text(json.dumps({'nodes':[],'edges':[],'input_tokens':0,'output_tokens':0}, ensure_ascii=False), encoding=\"utf-8\")
    print('No code files - skipping AST extraction')
"
```

#### Part B - Semantic extraction (parallel subagents)

**Fast path:** If detection found zero docs, papers, and images (code-only corpus), skip Part B entirely and go straight to Part C. AST handles code - there is nothing for semantic subagents to do. **First write an empty semantic file** so Part C's merge has its input (it reads `.graphify_semantic.json` unconditionally; without this a code-only run hits `FileNotFoundError`):

```bash
$(cat graphify-out/.graphify_python) -c "
import json
from pathlib import Path
Path('graphify-out/.graphify_semantic.json').write_text(json.dumps({'nodes':[],'edges':[],'hyperedges':[],'input_tokens':0,'output_tokens':0}), encoding='utf-8')
"
```

**MANDATORY: You MUST use the Agent tool here. Reading files yourself one-by-one is forbidden - it is 5-10x slower. If you do not use the Agent tool you are doing this wrong.**

Before dispatching subagents, print a timing estimate:
- Load `total_words` and file counts from `graphify-out/.graphify_detect.json`
- Estimate agents needed: `ceil(uncached_non_code_files / 22)` (chunk size is 20-25)
- Estimate time: ~45s per agent batch (they run in parallel, so total ≈ 45s × ceil(agents/parallel_limit))
- Print: "Semantic extraction: ~N files → X agents, estimated ~Ys"

**Step B0 - Check extraction cache first**

Before dispatching any subagents, check which files already have cached extraction results:

```bash
$(cat graphify-out/.graphify_python) -c "
import json
from graphify.cache import check_semantic_cache
from pathlib import Path

detect = json.loads(Path('graphify-out/.graphify_detect.json').read_text(encoding=\"utf-8\"))
# Only content files go to semantic extraction. Code is already covered structurally
# by the AST pass (Part A); flattening every category here makes subagents re-read
# every source file (#1392). Video is transcribed to a document in Step 2.5 first.
all_files = [f for cat in ('document', 'paper', 'image') for f in detect['files'].get(cat, [])]

cached_nodes, cached_edges, cached_hyperedges, uncached = check_semantic_cache(all_files)

# Always (re)write the cache file: write hits, else DELETE any leftover from a prior
# run so Part C never merges a stale .graphify_cached.json (#1392).
if cached_nodes or cached_edges or cached_hyperedges:
    Path('graphify-out/.graphify_cached.json').write_text(json.dumps({'nodes': cached_nodes, 'edges': cached_edges, 'hyperedges': cached_hyperedges}, ensure_ascii=False), encoding=\"utf-8\")
else:
    Path('graphify-out/.graphify_cached.json').unlink(missing_ok=True)
Path('graphify-out/.graphify_uncached.txt').write_text('\n'.join(uncached), encoding=\"utf-8\")
print(f'Cache: {len(all_files)-len(uncached)} files hit, {len(uncached)} files need extraction')
"
```

Only dispatch subagents for files listed in `graphify-out/.graphify_uncached.txt`. If all files are cached, skip to Part C directly.

**Step B1 - Split into chunks**

Load files from `graphify-out/.graphify_uncached.txt`. Split into chunks of 20-25 files each. Each image gets its own chunk (vision needs separate context). When splitting, group files from the same directory together so related artifacts land in the same chunk and cross-file relationships are more likely to be extracted.

**Step B2 - Dispatch ALL subagents in a single message (Codex)**

> **Codex platform:** Uses `spawn_agent` + `wait_agent` + `close_agent` instead of the Agent tool.
> Requires `multi_agent = true` under `[features]` in `~/.codex/config.toml`.
> If `spawn_agent` is unavailable, tell the user to add that config and restart Codex.

Call `spawn_agent` once per chunk — ALL in the same response so they run in parallel. Build the message by wrapping the extraction prompt in task-delegation framing:

```
spawn_agent(agent_type="worker", message="Your task is to perform the following. Follow the instructions below exactly.\n\n<agent-instructions>\n[extraction prompt, with FILE_LIST, CHUNK_NUM, TOTAL_CHUNKS, DEEP_MODE substituted]\n</agent-instructions>\n\nExecute this now. Output ONLY the structured JSON response.")
```

After all agents are dispatched, collect results sequentially in memory:
```
result = wait_agent(handle); close_agent(handle)   # repeat per handle
```

Parse each result as JSON. Accumulate nodes/edges/hyperedges across all results and write to `graphify-out/.graphify_semantic_new.json`. Codex collects in memory, so there are no per-chunk files on disk; the disk-based success checks in Step B3 do not apply — a chunk that returns invalid JSON is the failure signal instead.

Subagent prompt template:

See `references/extraction-spec.md` for the compact subagent prompt (rules, node-ID format, confidence rubric, hyperedge and vision rules, JSON schema). Load it only here, only when at least one chunk holds a doc, paper, or image; a pure-code corpus has skipped Part B and never reads it. Pass each agent that prompt verbatim with FILE_LIST, CHUNK_NUM, TOTAL_CHUNKS, and DEEP_MODE substituted, and have it return the JSON inline.

**Step B3 - Collect, cache, and merge**

Wait for all subagents. For each result:
- Check that `graphify-out/.graphify_chunk_NN.json` exists on disk — this is the success signal
- If the file exists and contains valid JSON with `nodes` and `edges`, include it and save to cache
- If the file is missing, the subagent was likely dispatched as read-only (Explore type) — print a warning: "chunk N missing from disk — subagent may have been read-only. Re-run with general-purpose agent." Do not silently skip.
- If a subagent failed or returned invalid JSON, print a warning and skip that chunk - do not abort

If more than half the chunks failed or are missing, stop and tell the user to re-run and ensure `subagent_type="general-purpose"` is used.

Merge all chunk files into `.graphify_semantic_new.json`. **After each Agent call completes, read the real token counts from the Agent tool result's `usage` field and write them back into the chunk JSON before merging** — the chunk JSON itself always has placeholder zeros. Then run:
```bash
$(cat graphify-out/.graphify_python) -c "
import json, glob
from pathlib import Path

chunks = sorted(glob.glob('graphify-out/.graphify_chunk_*.json'))
all_nodes, all_edges, all_hyperedges = [], [], []
total_in, total_out = 0, 0
for c in chunks:
    d = json.loads(Path(c).read_text(encoding=\"utf-8\"))
    all_nodes += d.get('nodes', [])
    all_edges += d.get('edges', [])
    all_hyperedges += d.get('hyperedges', [])
    total_in += d.get('input_tokens', 0)
    total_out += d.get('output_tokens', 0)
Path('graphify-out/.graphify_semantic_new.json').write_text(json.dumps({
    'nodes': all_nodes, 'edges': all_edges, 'hyperedges': all_hyperedges,
    'input_tokens': total_in, 'output_tokens': total_out,
}, indent=2, ensure_ascii=False), encoding=\"utf-8\")
print(f'Merged {len(chunks)} chunks: {total_in:,} in / {total_out:,} out tokens')
"
```

Save new results to cache:
```bash
$(cat graphify-out/.graphify_python) -c "
import json
from graphify.cache import save_semantic_cache
from pathlib import Path

new = json.loads(Path('graphify-out/.graphify_semantic_new.json').read_text(encoding=\"utf-8\")) if Path('graphify-out/.graphify_semantic_new.json').exists() else {'nodes':[],'edges':[],'hyperedges':[]}
saved = save_semantic_cache(new.get('nodes', []), new.get('edges', []), new.get('hyperedges', []))
print(f'Cached {saved} files')
"
```

Merge cached + new results into `graphify-out/.graphify_semantic.json`:
```bash
$(cat graphify-out/.graphify_python) -c "
import json
from pathlib import Path

cached = json.loads(Path('graphify-out/.graphify_cached.json').read_text(encoding=\"utf-8\")) if Path('graphify-out/.graphify_cached.json').exists() else {'nodes':[],'edges':[],'hyperedges':[]}
new = json.loads(Path('graphify-out/.graphify_semantic_new.json').read_text(encoding=\"utf-8\")) if Path('graphify-out/.graphify_semantic_new.json').exists() else {'nodes':[],'edges':[],'hyperedges':[]}

all_nodes = cached['nodes'] + new.get('nodes', [])
all_edges = cached['edges'] + new.get('edges', [])
all_hyperedges = cached.get('hyperedges', []) + new.get('hyperedges', [])
seen = set()
deduped = []
for n in all_nodes:
    if n['id'] not in seen:
        seen.add(n['id'])
        deduped.append(n)

merged = {
    'nodes': deduped,
    'edges': all_edges,
    'hyperedges': all_hyperedges,
    'input_tokens': new.get('input_tokens', 0),
    'output_tokens': new.get('output_tokens', 0),
}
Path('graphify-out/.graphify_semantic.json').write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding=\"utf-8\")
print(f'Extraction complete - {len(deduped)} nodes, {len(all_edges)} edges ({len(cached[\"nodes\"])} from cache, {len(new.get(\"nodes\",[]))} new)')
"
```
Clean up temp files: `rm -f graphify-out/.graphify_cached.json graphify-out/.graphify_uncached.txt graphify-out/.graphify_semantic_new.json`

#### Part C - Merge AST + semantic into final extraction

```bash
$(cat graphify-out/.graphify_python) -c "
import sys, json
from pathlib import Path

ast = json.loads(Path('graphify-out/.graphify_ast.json').read_text(encoding=\"utf-8\"))
sem = json.loads(Path('graphify-out/.graphify_semantic.json').read_text(encoding=\"utf-8\"))

# Merge: AST nodes first, semantic nodes deduplicated by id
seen = {n['id'] for n in ast['nodes']}
merged_nodes = list(ast['nodes'])
for n in sem['nodes']:
    if n['id'] not in seen:
        merged_nodes.append(n)
        seen.add(n['id'])

merged_edges = ast['edges'] + sem['edges']
merged_hyperedges = sem.get('hyperedges', [])
merged = {
    'nodes': merged_nodes,
    'edges': merged_edges,
    'hyperedges': merged_hyperedges,
    'input_tokens': sem.get('input_tokens', 0),
    'output_tokens': sem.get('output_tokens', 0),
}
Path('graphify-out/.graphify_extract.json').write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding=\"utf-8\")
total = len(merged_nodes)
edges = len(merged_edges)
print(f'Merged: {total} nodes, {edges} edges ({len(ast[\"nodes\"])} AST + {len(sem[\"nodes\"])} semantic)')
"
```

### Step 4 - Build graph, cluster, analyze, generate outputs

**Before starting:** the code blocks below pass `directed=IS_DIRECTED` to `build_from_json()`. Replace `IS_DIRECTED` with `True` if `--directed` was given (builds a `DiGraph` preserving edge direction source→target), otherwise `False` (the default undirected `Graph`). Substitute it the same way you substitute `INPUT_PATH` — do not leave the literal `IS_DIRECTED` in the code.

```bash
mkdir -p graphify-out
$(cat graphify-out/.graphify_python) -c "
import sys, json
from graphify.build import build_from_json
from graphify.cluster import cluster, score_all
from graphify.analyze import god_nodes, surprising_connections, suggest_questions
from graphify.report import generate
from graphify.export import to_json
from pathlib import Path

extraction = json.loads(Path('graphify-out/.graphify_extract.json').read_text(encoding=\"utf-8\"))
detection  = json.loads(Path('graphify-out/.graphify_detect.json').read_text(encoding=\"utf-8\"))

# root= mirrors the --update runbook (#1361): relativize source_file to the same
# base so the full build and incremental --update never drift apart on re-extract.
G = build_from_json(extraction, root='INPUT_PATH', directed=IS_DIRECTED)
# Guard BEFORE any write: an empty extraction must not clobber a good graph.json /
# GRAPH_REPORT.md / analysis sidecar. Check immediately after build (#1392).
if G.number_of_nodes() == 0:
    print('ERROR: Graph is empty - extraction produced no nodes.')
    print('Possible causes: all files were skipped, binary-only corpus, or extraction failed.')
    raise SystemExit(1)
communities = cluster(G)
cohesion = score_all(G, communities)
tokens = {'input': extraction.get('input_tokens', 0), 'output': extraction.get('output_tokens', 0)}
gods = god_nodes(G)
surprises = surprising_connections(G, communities)
labels = {cid: 'Community ' + str(cid) for cid in communities}
# Placeholder questions - regenerated with real labels in Step 5
questions = suggest_questions(G, communities, labels)

# Export FIRST and honor the #479 shrink-guard: to_json returns False (writing
# nothing) when the new graph is smaller than the existing graph.json. Only write
# GRAPH_REPORT.md + the analysis sidecar when the graph was actually written, so
# they never describe a graph that graph.json doesn't contain (#1392).
wrote = to_json(G, communities, 'graphify-out/graph.json')
if not wrote:
    print('ERROR: refused to shrink graphify-out/graph.json (existing graph has more nodes; #479).')
    print('If this shrink is intentional (you deleted files), re-run a full build with --force.')
    raise SystemExit(1)
report = generate(G, communities, cohesion, labels, gods, surprises, detection, tokens, '.', suggested_questions=questions)
Path('graphify-out/GRAPH_REPORT.md').write_text(report, encoding=\"utf-8\")
analysis = {
    'communities': {str(k): v for k, v in communities.items()},
    'cohesion': {str(k): v for k, v in cohesion.items()},
    'gods': gods,
    'surprises': surprises,
    'questions': questions,
}
Path('graphify-out/.graphify_analysis.json').write_text(json.dumps(analysis, indent=2, ensure_ascii=False), encoding=\"utf-8\")
print(f'Graph: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges, {len(communities)} communities')
"
```

If this step prints `ERROR: Graph is empty`, stop and tell the user what happened - do not proceed to labeling or visualization.

Replace INPUT_PATH with the actual path.

### Step 5 - Label communities

Read `graphify-out/.graphify_analysis.json`. For each community key, look at its node labels and write a 2-5 word plain-language name (e.g. "Attention Mechanism", "Training Pipeline", "Data Loading").

Then regenerate the report and save the labels for the visualizer:

```bash
$(cat graphify-out/.graphify_python) -c "
import sys, json
from graphify.build import build_from_json
from graphify.cluster import score_all
from graphify.analyze import god_nodes, surprising_connections, suggest_questions
from graphify.report import generate
from pathlib import Path

extraction = json.loads(Path('graphify-out/.graphify_extract.json').read_text(encoding=\"utf-8\"))
detection  = json.loads(Path('graphify-out/.graphify_detect.json').read_text(encoding=\"utf-8\"))
analysis   = json.loads(Path('graphify-out/.graphify_analysis.json').read_text(encoding=\"utf-8\"))

# root= as in Step 4 / the --update runbook (#1361) — same base for node-key parity.
G = build_from_json(extraction, root='INPUT_PATH', directed=IS_DIRECTED)
communities = {int(k): v for k, v in analysis['communities'].items()}
cohesion = {int(k): v for k, v in analysis['cohesion'].items()}
tokens = {'input': extraction.get('input_tokens', 0), 'output': extraction.get('output_tokens', 0)}

# LABELS - replace these with the names you chose above
labels = LABELS_DICT

# Regenerate questions with real community labels (labels affect question phrasing)
questions = suggest_questions(G, communities, labels)

report = generate(G, communities, cohesion, labels, analysis['gods'], analysis['surprises'], detection, tokens, '.', suggested_questions=questions)
Path('graphify-out/GRAPH_REPORT.md').write_text(report, encoding=\"utf-8\")
Path('graphify-out/.graphify_labels.json').write_text(json.dumps({str(k): v for k, v in labels.items()}, ensure_ascii=False), encoding=\"utf-8\")
print('Report updated with community labels')
"
```

Replace `LABELS_DICT` with the actual dict you constructed (e.g. `{0: "Attention Mechanism", 1: "Training Pipeline"}`).
Replace INPUT_PATH with the actual path.

### Step 6 - Generate Obsidian vault (opt-in) + HTML

**Generate HTML always** (unless `--no-viz`). **Obsidian vault only if `--obsidian` was explicitly given** — skip it otherwise, it generates one file per node.

If `--obsidian` was given:

- If `--obsidian-dir <path>` was also given, pass it via `--dir`. Otherwise defaults to `graphify-out/obsidian`.

```bash
graphify export obsidian
# or with custom dir: graphify export obsidian --dir ~/vaults/my-project
```

Generate the HTML graph (always, unless `--no-viz`):

```bash
graphify export html  # auto-aggregates to community view if graph > 5000 nodes
# or: graphify export html --no-viz
```

### Steps 6b-8 - Wiki, Neo4j, FalkorDB, SVG, GraphML, MCP, benchmark (only on their flags)

These run only when their flag is present (`--wiki`, `--neo4j`/`--neo4j-push`, `--falkordb`/`--falkordb-push`, `--svg`, `--graphml`, `--mcp`) or, for the token-reduction benchmark, when `total_words` exceeds 5,000. A default run with no export flags skips all of them. See `references/exports.md` for each one. Run any `--wiki` export before Step 9 cleanup so `.graphify_labels.json` is still available.

---

### Step 9 - Save manifest, update cost tracker, clean up, and report

```bash
$(cat graphify-out/.graphify_python) -c "
import json
from pathlib import Path
from datetime import datetime, timezone
from graphify.detect import save_manifest

# Save manifest for --update
detect = json.loads(Path('graphify-out/.graphify_detect.json').read_text(encoding=\"utf-8\"))
# In --update mode, 'all_files' carries the full corpus; 'files' is the changed
# subset. Full-rebuild mode populates only 'files', so the fallback handles that.
save_manifest(detect.get('all_files') or detect['files'])

# Update cumulative cost tracker
extract = json.loads(Path('graphify-out/.graphify_extract.json').read_text(encoding=\"utf-8\"))
input_tok = extract.get('input_tokens', 0)
output_tok = extract.get('output_tokens', 0)

cost_path = Path('graphify-out/cost.json')
if cost_path.exists():
    cost = json.loads(cost_path.read_text(encoding=\"utf-8\"))
else:
    cost = {'runs': [], 'total_input_tokens': 0, 'total_output_tokens': 0}

cost['runs'].append({
    'date': datetime.now(timezone.utc).isoformat(),
    'input_tokens': input_tok,
    'output_tokens': output_tok,
    'files': detect.get('total_files', 0),
})
cost['total_input_tokens'] += input_tok
cost['total_output_tokens'] += output_tok
cost_path.write_text(json.dumps(cost, indent=2, ensure_ascii=False), encoding=\"utf-8\")

print(f'This run: {input_tok:,} input tokens, {output_tok:,} output tokens')
print(f'All time: {cost[\"total_input_tokens\"]:,} input, {cost[\"total_output_tokens\"]:,} output ({len(cost[\"runs\"])} runs)')
"
rm -f graphify-out/.graphify_detect.json graphify-out/.graphify_extract.json graphify-out/.graphify_ast.json graphify-out/.graphify_semantic.json graphify-out/.graphify_analysis.json
find graphify-out -maxdepth 1 -name '.graphify_chunk_*.json' -delete 2>/dev/null
rm -f graphify-out/.needs_update 2>/dev/null || true
```

Tell the user (omit the obsidian line unless --obsidian was given):
```
Graph complete. Outputs in PATH_TO_DIR/graphify-out/

  graph.html            - interactive graph, open in browser
  GRAPH_REPORT.md       - audit report
  graph.json            - raw graph data
  obsidian/             - Obsidian vault (only if --obsidian was given)
```

If graphify saved you time, consider supporting it: https://github.com/sponsors/safishamsi

Replace PATH_TO_DIR with the actual absolute path of the directory that was processed.

Then paste these sections from GRAPH_REPORT.md directly into the chat:
- God Nodes
- Surprising Connections
- Suggested Questions

Do NOT paste the full report - just those three sections. Keep it concise.

Then immediately offer to explore. Pick the single most interesting suggested question from the report - the one that crosses the most community boundaries or has the most surprising bridge node - and ask:

> "The most interesting question this graph can answer: **[question]**. Want me to trace it?"

If the user says yes, run `/graphify query "[question]"` on the graph and walk them through the answer using the graph structure - which nodes connect, which community boundaries get crossed, what the path reveals. Keep going as long as they want to explore. Each answer should end with a natural follow-up ("this connects to X - want to go deeper?") so the session feels like navigation, not a one-shot report.

The graph is the map. Your job after the pipeline is to be the guide.

---

## Interpreter guard for subcommands

Before running any subcommand below (`--update`, `--cluster-only`, `query`, `path`, `explain`, `add`), check that `.graphify_python` exists. If it's missing (e.g. user deleted `graphify-out/`), re-resolve the interpreter first:

```bash
if [ ! -f graphify-out/.graphify_python ]; then
    GRAPHIFY_BIN=$(which graphify 2>/dev/null)
    if [ -n "$GRAPHIFY_BIN" ]; then
        PYTHON=$(head -1 "$GRAPHIFY_BIN" | tr -d '#!')
        case "$PYTHON" in *[!a-zA-Z0-9/_.-]*) PYTHON="python3" ;; esac
    else
        PYTHON="python3"
    fi
    mkdir -p graphify-out
    "$PYTHON" -c "import sys; open('graphify-out/.graphify_python', 'w', encoding='utf-8').write(sys.executable)"
fi
```

## For --update and --cluster-only

Both are non-default subcommands. `--update` re-extracts only new or changed files; `--cluster-only` reruns clustering on the existing graph. See `references/update.md` for both flows.

---

## For /graphify query

When `graphify-out/graph.json` already exists and the user asks a question about the corpus, answer from the graph rather than rebuilding it:

```bash
graphify query "<question>"
```

Before traversal, expand the question against the graph's own vocabulary so a wording mismatch does not collapse the answer to noise. If the `graphify query` CLI is unavailable, fall back to an inline NetworkX traversal of `graphify-out/graph.json`. Answer using only what the graph output contains, and quote `source_location` when citing a specific fact. For that vocab-expansion step, the BFS/DFS traversal modes, the `--budget` cap, the NetworkX fallback, `save-result` feedback, and the `/graphify path` and `/graphify explain` flows, see `references/query.md`.

---

## For /graphify add and --watch

Neither is part of the default build. When the user runs `/graphify add <url>` to fetch a URL into the corpus, or passes `--watch` to auto-rebuild on file changes, see `references/add-watch.md`.

---

## For the commit hook and native CLAUDE.md integration

When the user asks to install the post-commit auto-rebuild hook or wire graphify into a project's CLAUDE.md, see `references/hooks.md`.

---

## Honesty Rules

- Never invent an edge. If unsure, use AMBIGUOUS.
- Never skip the corpus check warning.
- Always show token cost in the report.
- Never hide cohesion scores behind symbols - show the raw number.
- Never run HTML viz on a graph with more than 5,000 nodes without warning the user.

exec
/bin/bash -lc "rtk codegraph impact 'newForkRunner'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph impact 'ProcessSidecar.Enrich'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph impact 'Runner.Run'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph impact 'ProcessSidecar.Plan'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph impact 'ChildExclusion.Shared'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph impact 'ChildExclusion.Exclusive'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph impact 'ProcessSidecar.Index'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph impact 'ProcessSidecar.VisualGraph'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph impact 'ProcessSidecar.Canonical'" in /home/jo/rf/ragflow_go-excl
 succeeded in 629ms:

Impact of changing "ChildExclusion.Exclusive" — 16 affected symbols:

method ChildExclusion::Exclusive (go) — internal/ingestion/forkrun/exclusion.go:101
internal/ingestion/forkrun/exclusion.go
  method      Exclusive:101

internal/ingestion/forkrun/exclusion_test.go
  function    TestChildExclusionWaitReturnsALostLease:267
  function    TestChildExclusionOwnerTokenPasses:206
  function    takeExclusive:57
  function    TestChildExclusionCancelledPendingExclusiveClearsThePreference:180
  function    TestChildExclusionPendingExclusiveBlocksNewSharedTakes:150
  function    TestChildExclusionExclusiveWaitsForEveryHolder:111
  function    TestChildExclusionWaitReturnsTheContextError:236

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestALookaheadBlockedAtSharedReturnsPreempted:913
  function    TestVisualGraphBlockedAtSharedIsShutdownOrLeaseLost:861
  function    TestBackfillOfASmallSourceBlockedBehindALargeRunLeavesTheMarkerOnStop:818
  function    TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext:695
  function    TestARunStoppedWhileItsLookaheadIsBlockedReturns:961
  function    TestEntriesTakeSharedBeforeTheirLeases:425

internal/service/dataset/fork_vision_settings.go
  method      updateForkDatasetVision:250

internal/service/dataset/fork_routes.go
  method      UpdateForkDataset:421


 succeeded in 642ms:

Impact of changing "newForkRunner" — 9 affected symbols:

function newForkRunner (go) — internal/ingestion/service/fork_document.go:54
internal/ingestion/service/fork_document.go
  function    newForkRunner:54
  method      forkRunner:44
  method      sweepForkPurges:361
  method      runForkDocument:236

internal/ingestion/service/fork_lookahead_config_test.go
  function    TestForkRunnerRefusesMoreLookaheadSlotsThanTheLockHas:16

internal/ingestion/service/fork_visual_graph.go
  method      newVisualGraphSweep:86

internal/ingestion/service/fork_enrichment.go
  method      sweepForkEnrichmentMarkers:250
  method      sweepForkEnrichment:178
  method      runForkEnrichment:152


 succeeded in 639ms:

Impact of changing "ProcessSidecar.Index" — 35 affected symbols:

method ProcessSidecar::Index (go) — internal/ingestion/forkrun/sidecar.go:204
internal/ingestion/forkrun/sidecar.go
  method      Index:204

internal/ingestion/forkrun/settings_fence_test.go
  function    TestIndexFencesASettingsChange:30
  function    TestIndexReportsAMismatchAfterAGenerationChangeAsSuch:122
  function    TestIndexFencesAStaleVisionRange:98

internal/ingestion/forkrun/index_slots_test.go
  function    TestIndexHoldsTheTenantLockByReadiness:108
  function    TestIndexEscalatesWhenTheCollectionStopsBeingReady:146
  function    TestVisionSlotsAdmitConcurrentRanges:304
  function    TestSharedIndexAnswersTheEnsureFromTheLiveIndex:248
  function    TestSharedIndexRefusesTheVisionCreateBeforeTheRecord:176

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun:492
  function    TestEntriesHoldSharedAroundTheChild:321
  function    TestEntriesRefuseWithoutTheChildExclusion:266
  function    TestEntriesTakeSharedBeforeTheirLeases:425
  method      Index:161

internal/ingestion/forkrun/sidecar_test.go
  function    TestIndexServesSettingsBackendFailuresAsFailures:447
  function    TestIndexReturnsTheGatewayCacheRefusals:544
  function    TestIndexSettingsVerdictsAreRefusals:400
  function    runIndexUntilCancelled:113
  function    TestIndexSkipsCompensationAfterALostLease:158
  function    TestIndexCompensatesACancelledAttempt:172
  function    TestIndexNamesTheGatewayRefusal:212
  function    earlyCheckIndex:263
  function    TestIndexRefusesChangedVisionSettingsBeforeAnyCall:274
  function    TestEarlySettingsCheckLeavesUnclearStatesToTheGateway:324
  function    TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint:642

internal/ingestion/forkrun/failure_message_test.go
  function    TestIndexBackendFailureKeepsTheForksMessage:207
  function    TestIndexCompensatesAMessageBearingFailure:155

internal/ingestion/forkrun/vision_test.go
  function    TestVisionLeaseOrderIsRunVisionTenant:634
  function    TestIndexRefusesWhatItCannotRunSafely:757
  function    TestLostVisionLeaseStopsTheRange:661
  function    TestVisionRuntimeExcludesTwoTenants:704

internal/ingestion/forkrun/toc_test.go
  function    TestProcessSidecarWiresTheLLMCacheRoute:468

internal/ingestion/forkrun/vision_replay_manual_test.go
  method      Index:204

internal/ingestion/forkrun/runner.go
  method      Index:51
  method      indexRange:701


 succeeded in 661ms:

Impact of changing "ProcessSidecar.Enrich" — 12 affected symbols:

method ProcessSidecar::Enrich (go) — internal/ingestion/forkrun/enrich.go:237
internal/ingestion/forkrun/enrich.go
  method      Enrich:237
  method      Enrich:30
  method      Enrich:87

internal/ingestion/forkrun/enrich_test.go
  function    TestProcessSidecarEnrichAdmitsAnExistingVisionCollection:474
  function    TestProcessSidecarEnrichFencesTheSettings:504
  function    TestProcessSidecarEnrichAdmitsTheWholeInventory:518
  function    TestProcessSidecarEnrichRefusesTheCheckpoint:457
  function    TestProcessSidecarEnrichCallsWithoutCompensation:439

internal/ingestion/forkrun/slot_lock_test.go
  function    TestEnrichHoldsTheTenantLockExclusive:300

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestEntriesHoldSharedAroundTheChild:321
  function    TestEntriesRefuseWithoutTheChildExclusion:266
  function    TestEntriesTakeSharedBeforeTheirLeases:425


 succeeded in 651ms:

Impact of changing "ChildExclusion.Shared" — 69 affected symbols:

method ChildExclusion::Shared (go) — internal/ingestion/forkrun/exclusion.go:59
internal/ingestion/forkrun/exclusion.go
  method      Shared:59

internal/ingestion/forkrun/exclusion_test.go
  function    TestChildExclusionWaitReturnsALostLease:267
  function    takeShared:41
  function    TestChildExclusionCancelledPendingExclusiveClearsThePreference:180
  function    TestChildExclusionOwnerTokenPasses:206
  function    TestChildExclusionPendingExclusiveBlocksNewSharedTakes:150
  function    TestChildExclusionSharedHoldersOverlap:91
  function    TestChildExclusionWaitReturnsTheContextError:236
  function    TestChildExclusionExclusiveWaitsForEveryHolder:111

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestALargeRunBlockedAtExclusiveEndsWithItsContext:731
  function    TestALookaheadBlockedAtSharedReturnsPreempted:913
  function    TestEntriesRefuseWithoutTheChildExclusion:266
  function    TestARunStoppedWhileItsLookaheadIsBlockedReturns:961
  method      Canonical:153
  function    TestEntriesHoldSharedAroundTheChild:321
  function    TestEntriesTakeSharedBeforeTheirLeases:425
  function    TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun:492
  method      Index:161
  function    TestAnOrdinaryChildWaitsForTheLargeRun:592
  function    TestTheLargeRunWaitsForAnInFlightChild:649
  method      Plan:137

internal/ingestion/forkrun/sidecar.go
  method      Canonical:186
  method      Index:204
  method      Plan:170

internal/ingestion/forkrun/lookahead_test.go
  function    TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand:687
  method      Canonical:629

internal/ingestion/forkrun/record_manual_test.go
  method      Canonical:63
  method      Plan:59

internal/ingestion/forkrun/runner.go
  method      Canonical:50
  method      Index:51
  method      Plan:49

internal/ingestion/forkrun/visualgraph.go
  method      VisualGraph:163

internal/ingestion/forkrun/visualgraph_test.go
  function    TestVisualGraphSidecarStartFailureIsFailed:1171
  method      run:507

internal/ingestion/service/fork_visual_graph.go
  method      VisualGraph:30

internal/ingestion/forkrun/enrich.go
  method      Enrich:237
  method      Enrich:30

internal/ingestion/forkrun/enrich_test.go
  function    TestProcessSidecarEnrichAdmitsAnExistingVisionCollection:474
  function    TestProcessSidecarEnrichFencesTheSettings:504
  function    TestProcessSidecarEnrichAdmitsTheWholeInventory:518
  function    TestProcessSidecarEnrichRefusesTheCheckpoint:457
  function    TestProcessSidecarEnrichCallsWithoutCompensation:439

internal/ingestion/forkrun/slot_lock_test.go
  function    TestEnrichHoldsTheTenantLockExclusive:300

internal/ingestion/forkrun/settings_fence_test.go
  function    TestIndexFencesASettingsChange:30
  function    TestIndexReportsAMismatchAfterAGenerationChangeAsSuch:122
  function    TestIndexFencesAStaleVisionRange:98

internal/ingestion/forkrun/index_slots_test.go
  function    TestIndexHoldsTheTenantLockByReadiness:108
  function    TestIndexEscalatesWhenTheCollectionStopsBeingReady:146
  function    TestVisionSlotsAdmitConcurrentRanges:304
  function    TestSharedIndexAnswersTheEnsureFromTheLiveIndex:248
  function    TestSharedIndexRefusesTheVisionCreateBeforeTheRecord:176

internal/ingestion/forkrun/sidecar_test.go
  function    TestIndexServesSettingsBackendFailuresAsFailures:447
  function    TestIndexReturnsTheGatewayCacheRefusals:544
  function    TestIndexSettingsVerdictsAreRefusals:400
  function    runIndexUntilCancelled:113
  function    TestIndexNamesTheGatewayRefusal:212
  function    earlyCheckIndex:263
  function    TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint:642

internal/ingestion/forkrun/failure_message_test.go
  function    TestIndexBackendFailureKeepsTheForksMessage:207
  function    TestIndexCompensatesAMessageBearingFailure:155

internal/ingestion/forkrun/vision_test.go
  function    TestVisionLeaseOrderIsRunVisionTenant:634
  function    TestIndexRefusesWhatItCannotRunSafely:757
  function    TestLostVisionLeaseStopsTheRange:661
  function    TestVisionRuntimeExcludesTwoTenants:704

internal/ingestion/forkrun/toc_test.go
  function    TestProcessSidecarWiresTheLLMCacheRoute:468

internal/ingestion/forkrun/vision_replay_manual_test.go
  method      Index:204
  method      Plan:115

internal/ingestion/forkrun/plan_manual_test.go
  function    TestManualPlanThroughTheRealSidecar:24

internal/ingestion/forkrun/enrichment.go
  method      Plan:704


 succeeded in 666ms:

Impact of changing "Runner.Run" — 2 distinct definitions (each with its own blast radius; narrow with --file):

method Runner::Run (go) — internal/agent/canvas/runner.go:260 — 85 affected symbols:

internal/agent/canvas/runner.go
  method      Run:260

internal/agent/canvas/runner_cancel_test.go
  function    TestRunnerUsesSessionMetadata:35
  function    TestRunnerParentContextCancelsManagedRun:49
  function    TestRunnerDropsEventsAfterConsumerCancellation:119
  function    TestRunnerEmitsCancelledEvent:71

internal/ingestion/forkrun/lookahead_test.go
  function    TestNoIndexStartsAfterAnOriginRecordedBeforeItsAdmission:706
  function    TestAPoolCancelledCanonicalIsNeverTheReturnedError:490
  function    TestASlowSlotTryNeverDelaysTheOrigin:839
  function    TestLookaheadWithoutAFreeSlotRunsTodaysInterleaving:299
  function    TestALostRunLeaseIsNotLoggedAsASlotLapse:950
  function    TestIndexErrorKillsTheLookaheadAndIsReturned:412
  function    TestASlotTryErrorRunsTodaysInterleaving:523
  function    TestOverlappingRangesRunTodaysInterleaving:362
  function    TestLookaheadErrorWaitsForTheRunningIndex:453
  function    TestACanonicalErrorIsTheOriginBeforeItsSlotIsReleased:773
  function    TestASlotTakenAfterTheHeadStartedTheRangeIsReleased:878
  function    TestLookaheadIndexesInRangeOrderWithinTheWindowAndTheSlots:250

internal/ingestion/forkrun/runner_test.go
  function    TestRunnerFailsClosedOnRefusedStage:422
  function    TestRunnerFailsWithTheForksMessageWhenItPlansNoTask:442
  function    TestRunnerReadsAvailabilityPerRange:467
  function    TestRunnerPurgesAPriorRunOnlyAfterAdmission:544
  function    TestForkSeesTheLegacyParserIDOfABuiltinAlias:687
  function    TestRunnerRequiresProfileAndRunIdentity:673
  function    TestRunnerIndexesEachRangeAndFoldsMetadata:387
  function    TestRunnerRefusesASourceOfAnotherSize:663
  function    TestRunnerReportsSkippedRegionImages:773
  function    TestPlanAndRangeTasksCarryTheSameConfigs:726
  function    TestRunnerStoresNoObjectItCouldNotInventory:655

internal/ingestion/forkrun/toc_test.go
  function    TestRunnerCountsTheTOCChunkOfEachRangeThatHasOne:199
  function    TestRunnerReportsLLMCacheFailures:349
  function    TestRunnerAdmitsTOCWhenThePlanRefusesNothing:242

internal/agent/canvas/run_error_test.go
  function    TestRunnerRedactsInternalRunError:28

internal/ingestion/forkrun/failure_message_test.go
  function    runFailedRange:30
  function    TestRangeFailureWithoutAMessageKeepsTodaysText:68
  function    TestRangeFailureMessageSurvivesCompensationErrors:82
  function    TestRangeFailureCarriesTheForksMessage:53

internal/agent/canvas/fork_refusal_test.go
  function    TestCanvasRunCarriesTheForkRefusal:52
  function    TestCanvasRunServesAForkDataset:101

internal/ingestion/forkrun/settings_fence_test.go
  function    TestRunCarriesTheSettingsGeneration:74

internal/ingestion/forkrun/vision_test.go
  function    TestVisionAttemptRoutes:238

internal/ingestion/forkrun/budget_test.go
  function    sequentialOutput:395
  function    TestAPreemptedLookaheadRerunsAsTheHead:442
  function    TestAPreemptionAtTheObjectWritesReruns:488
  function    TestACallFinishedBeforeThePreemptKeepsItsResult:523

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestALookaheadBlockedAtSharedReturnsPreempted:913

internal/ingestion/forkrun/admit_test.go
  function    TestAdmissionRequestMatchesThePlanRequest:79

internal/service/agent.go
  method      RunAgent:1710
  method      runReleasedAgent:2119
  method      RunAgentWithWebhook:92

internal/service/chat_channel_agent_test.go
  function    TestChatChannelAgentUpdatesPreserveConversation:244

internal/service/agent_run_e2e_test.go
  function    TestRunAgent_RealCanvas_BeginMessage:164
  function    TestRunAgent_RealCanvas_CompileFails:1483
  function    TestRunAgent_NewSessionPersistsHistoryForNextTurn:361
  function    TestRunAgent_InterruptPersistsPartialAssistantHistory:669
  function    TestRunAgent_NoFilesRunsNormally:2158
  function    TestRunAgent_FilesPopulateIteration:1953
  function    TestRunAgent_MissingUploadEmitsError:2086
  function    TestRunAgent_ExeSQLConfigErrorIsUserFacing:1544
  function    TestRunAgent_RunTracker_AttachCheckpoint_CallSequence:1838
  function    TestRunAgent_RejectsSessionOwnedByAnotherUser:444
  function    TestRunAgent_RealCanvas_WaitForUserResume:522
  function    TestRunAgent_RealCanvas_InvokeFails:1733
  function    TestRunAgent_SessionHistoryFeedsSysHistoryAndPersists:235
  function    TestRunAgent_RealCanvas_GroupedParallelOuterFollower:845
  function    TestRunAgent_AllFixture_IterationFormatsItems:1196
  function    TestRunAgent_AllFixture_LoopInterruptResume:974
  function    TestRunAgent_RealCanvas_WaitForUserResume_EventSemantics:747
  function    TestRunAgent_AllFixture_LoopInterruptResume_MultiTurn:1097
  function    TestRunAgent_AllFixture_DataOps:1389
  function    TestRunAgent_AllFixture_CategorizeResume:1588
  function    TestRunAgent_AllFixture_VarAssigner:1307

internal/service/agent_test.go
  function    TestRunAgent_VersionNotFound:608
  function    TestRunAgent_VersionBelongsToOtherCanvas:550
  function    TestRunAgent_NoVersionPublishedPlaceholder:665
  function    TestRunAgent_StorageErrorFromCanvasAccess:800
  function    TestRunAgentRejectsUntrustedSessionContinuation:746

internal/service/agent_deferred_failure_test.go
  function    TestRunAgent_DeferredAgentModelFailureStaysInChatStream:62

internal/service/agent_cancel_test.go
  function    TestRunAgentInitializationFailureReleasesActiveSession:143

internal/service/agent_tool_history_test.go
  function    TestRunAgent_ToolHistoryPersists:27

internal/service/agent_persistence_test.go
  function    TestPersistAgentRunSessionPreservesThinking:122

internal/handler/agent.go
  method      RunAgent:72

internal/service/chat_channel_agent.go
  method      RunAgent:30

internal/service/bot.go
  method      AgentbotCompletion:143

internal/handler/agent_wait_for_user_test.go
  method      RunAgent:98
  function    waitForUserRoutes:133


method Runner::Run (go) — internal/ingestion/forkrun/runner.go:259 — 53 affected symbols:

internal/ingestion/forkrun/runner.go
  method      Run:259

internal/ingestion/forkrun/large_source_test.go
  function    TestRunnerStopOrLostLeaseDuringTheGateWait:191
  function    TestRunnerReadsASmallSourceWithoutTheGate:112
  function    TestRunnerHoldsTheGateAroundALargeSource:125
  function    TestRunnerWaitsForTheGateThenProceeds:149
  function    TestRunnerGateTimeoutIsBusyWithoutAWrite:170
  function    TestRunnerLostGateIsALostLeaseNotAStop:221
  function    TestRunnerRefusesALargeSourceWithoutAGate:253

internal/ingestion/forkrun/runner_test.go
  function    TestRunnerRefusesACustomPipelineFirst:633
  function    TestRunnerPurgesAPriorRunOnlyAfterAdmission:544
  function    TestRunnerReportsSkippedRegionImages:773
  function    TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger:616
  function    TestRunnerFinishesAnOpenPurge:593

internal/ingestion/forkrun/vision_test.go
  function    TestRunnerAdmitsTheNonPDFSentinelForVision:109
  function    TestRunnerVisionRangesCarryTheVisionInputs:50
  function    TestRunnerRefusesVisionBeforeTheLedger:201
  function    TestRunnerNonVisionRangeCarriesNoVisionFields:181
  function    TestVisionIndexRequestIsWhatTheSidecarReads:148

internal/ingestion/forkrun/budget_test.go
  function    TestAFailedRerunIsTheOrigin:679
  function    TestEveryRunEntersTheChildBudget:784
  function    TestAnIndependentErrorRacingAPreemptIsTheOrigin:705
  function    TestAnAdoptedLookaheadIsNeverPreempted:728
  function    TestAPreemptedLookaheadRerunsAsTheHead:442
  function    TestARunLeavesTheBudgetAfterItsLookaheadIsReaped:810
  function    TestAPreemptionAtTheObjectWritesReruns:488
  function    TestACallFinishedBeforeThePreemptKeepsItsResult:523

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestALookaheadBlockedAtSharedReturnsPreempted:913
  function    TestRunHoldsExclusiveInsideTheGateAroundALargeSource:537
  function    TestEntriesRefuseWithoutTheChildExclusion:266
  function    runAsync:222
  function    TestTwoLargeRunsSerializeAtTheGate:1005
  function    TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun:492
  function    TestCanonicalHoldsSharedAroundTheChild:372
  function    TestALargeRunBlockedAtExclusiveEndsWithItsContext:731
  function    TestAnOrdinaryChildWaitsForTheLargeRun:592
  function    TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext:695
  function    TestARunStoppedWhileItsLookaheadIsBlockedReturns:961
  function    TestTheLargeRunWaitsForAnInFlightChild:649
  function    TestTheLargeRunsOwnChildrenPassUnderItsExclusive:564

internal/ingestion/forkrun/lookahead_test.go
  function    TestGatedSourceRunsTodaysInterleaving:391
  function    TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome:635
  function    TestLookaheadOffRunsTodaysInterleaving:333
  function    TestALapsedSlotDoesNotEndTheCall:544

internal/ingestion/forkrun/admit_test.go
  function    TestAdmitModelsIsSharedByRunAndRequest:124

internal/ingestion/forkrun/vision_replay_manual_test.go
  function    TestManualReplayTheOracleRange:291

internal/ingestion/forkrun/toc_test.go
  function    TestRunnerRefusesTOCBeforeTheLedger:264
  function    TestRunnerTOCRangesCarryTheChatModel:143
  function    TestTOCIndexRequestIsWhatTheSidecarReads:104
  function    TestRunnerNonTOCRangesCarryNoChatModel:178
  function    TestRunnerCloudModeRefusesWithoutAChatKeyBeforeAnyWork:303

internal/ingestion/forkrun/record_manual_test.go
  function    TestManualRecordTheIndexedRun:179

internal/ingestion/service/fork_document.go
  method      runForkDocument:236

internal/ingestion/service/ingestion_service.go
  method      defaultRunDocumentTask:1280


 succeeded in 665ms:

Impact of changing "ProcessSidecar.Canonical" — 10 affected symbols:

method ProcessSidecar::Canonical (go) — internal/ingestion/forkrun/sidecar.go:186
internal/ingestion/forkrun/sidecar.go
  method      Canonical:186

internal/ingestion/forkrun/lookahead_test.go
  function    TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand:687
  method      Canonical:629

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestALookaheadBlockedAtSharedReturnsPreempted:913
  function    TestEntriesRefuseWithoutTheChildExclusion:266
  function    TestARunStoppedWhileItsLookaheadIsBlockedReturns:961
  method      Canonical:153

internal/ingestion/forkrun/runner.go
  method      Canonical:50
  method      canonicalRange:458

internal/ingestion/forkrun/record_manual_test.go
  method      Canonical:63


 succeeded in 702ms:

Impact of changing "ProcessSidecar.Plan" — 13 affected symbols:

method ProcessSidecar::Plan (go) — internal/ingestion/forkrun/sidecar.go:170
internal/ingestion/forkrun/sidecar.go
  method      Plan:170

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestAnOrdinaryChildWaitsForTheLargeRun:592
  function    TestEntriesHoldSharedAroundTheChild:321
  function    TestEntriesRefuseWithoutTheChildExclusion:266
  function    TestTheLargeRunWaitsForAnInFlightChild:649
  method      Plan:137

internal/ingestion/forkrun/plan_manual_test.go
  function    TestManualPlanThroughTheRealSidecar:24

internal/ingestion/forkrun/enrichment.go
  method      Plan:704
  method      queueSource:801

internal/ingestion/forkrun/runner.go
  method      Plan:49
  method      run:301

internal/ingestion/forkrun/record_manual_test.go
  method      Plan:59

internal/ingestion/forkrun/vision_replay_manual_test.go
  method      Plan:115


 succeeded in 706ms:

Impact of changing "ProcessSidecar.VisualGraph" — 32 affected symbols:

method ProcessSidecar::VisualGraph (go) — internal/ingestion/forkrun/visualgraph.go:163
internal/ingestion/forkrun/visualgraph.go
  method      VisualGraph:163

internal/ingestion/forkrun/visualgraph_test.go
  function    TestVisualGraphSidecarStartFailureIsFailed:1171
  method      run:507
  function    TestVisualGraphPendingPurgeGetsTheFenceWithinOneMutation:1124
  function    TestVisualGraphDatasetGoneSupersedes:920
  function    TestVisualGraphEmptyTokenBuilds:865
  function    TestVisualGraphRefusesAnEngineWithoutTheWipe:1198
  function    TestVisualGraphAcquireTimeoutIsContended:613
  function    TestVisualGraphAcquireHoldsTheLockAfterReturning:636
  function    TestVisualGraphFenceBackendErrorIsAFailure:1031
  function    TestVisualGraphBumpPendingSupersedes:936
  function    TestVisualGraphLostBuildLeaseDoesNotWipe:768
  function    TestVisualGraphLostCollectionHoldRefusesTheNextWrite:692
  function    TestVisualGraphEmptyTokenThenPurgeSupersedes:904
  function    TestVisualGraphSettingsFenceRefusal:662
  function    TestVisualGraphShutdownIsReturnedNotWritten:788
  function    TestVisualGraphPurgeBetweenBatchesWipes:845
  function    TestVisualGraphWipeFailureIsFailed:753
  function    TestVisualGraphShutdownBeforeAnyWrite:807
  function    TestVisualGraphTokenReadOpensItsTransactionUnderTheFence:1047
  function    TestVisualGraphPurgeDuringTheComputeSupersedes:826
  function    TestVisualGraphAcquireWaitsForARelease:595
  function    TestVisualGraphFailureAfterAMutationWipes:738
  function    TestVisualGraphHoldEndingDuringTheFenceWaitRefuses:713
  function    TestVisualGraphSuccess:574
  function    TestVisualGraphBumpPendingAfterAMutationWipes:959

internal/ingestion/service/fork_visual_graph.go
  method      VisualGraph:30
  method      build:313

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestVisualGraphBlockedAtSharedIsShutdownOrLeaseLost:861
  function    TestEntriesRefuseWithoutTheChildExclusion:266
  function    TestVisualGraphHoldsSharedAroundTheChild:398

internal/ingestion/forkrun/slot_lock_test.go
  function    TestVisualGraphHoldsTheTenantLockExclusive:314


exec
/bin/bash -lc "rtk codegraph callers 'ChildExclusion.Exclusive'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'newForkRunner'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.Enrich'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.Index'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'Runner.Run'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.Plan'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ChildExclusion.Shared'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.Canonical'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.VisualGraph'" in /home/jo/rf/ragflow_go-excl
 succeeded in 499ms:

Callers of "newForkRunner" (2):

function newForkRunner (go) — internal/ingestion/service/fork_document.go:54
function    TestForkRunnerRefusesMoreLookaheadSlotsThanTheLockHas
  internal/ingestion/service/fork_lookahead_config_test.go:28

method      forkRunner
  internal/ingestion/service/fork_document.go:49


 succeeded in 519ms:

Callers of "ChildExclusion.Exclusive" (11):

method ChildExclusion::Exclusive (go) — internal/ingestion/forkrun/exclusion.go:101
function    TestChildExclusionWaitReturnsALostLease
  internal/ingestion/forkrun/exclusion_test.go:270

function    TestALookaheadBlockedAtSharedReturnsPreempted
  internal/ingestion/forkrun/exclusion_entries_test.go:916

function    TestVisualGraphBlockedAtSharedIsShutdownOrLeaseLost
  internal/ingestion/forkrun/exclusion_entries_test.go:867

function    TestBackfillOfASmallSourceBlockedBehindALargeRunLeavesTheMarkerOnStop
  internal/ingestion/forkrun/exclusion_entries_test.go:823

function    TestChildExclusionOwnerTokenPasses
  internal/ingestion/forkrun/exclusion_test.go:208

function    takeExclusive
  internal/ingestion/forkrun/exclusion_test.go:61

function    TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext
  internal/ingestion/forkrun/exclusion_entries_test.go:703

function    TestARunStoppedWhileItsLookaheadIsBlockedReturns
  internal/ingestion/forkrun/exclusion_entries_test.go:963

function    TestChildExclusionWaitReturnsTheContextError
  internal/ingestion/forkrun/exclusion_test.go:240

function    TestEntriesTakeSharedBeforeTheirLeases
  internal/ingestion/forkrun/exclusion_entries_test.go:451

method      updateForkDatasetVision
  internal/service/dataset/fork_vision_settings.go:255


 succeeded in 522ms:

Callers of "ProcessSidecar.Index" (20 of 29):

method ProcessSidecar::Index (go) — internal/ingestion/forkrun/sidecar.go:204
function    TestIndexFencesASettingsChange
  internal/ingestion/forkrun/settings_fence_test.go:57

function    TestIndexHoldsTheTenantLockByReadiness
  internal/ingestion/forkrun/index_slots_test.go:134

function    TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun
  internal/ingestion/forkrun/exclusion_entries_test.go:507

function    TestIndexServesSettingsBackendFailuresAsFailures
  internal/ingestion/forkrun/sidecar_test.go:490

function    TestIndexBackendFailureKeepsTheForksMessage
  internal/ingestion/forkrun/failure_message_test.go:232

function    TestIndexEscalatesWhenTheCollectionStopsBeingReady
  internal/ingestion/forkrun/index_slots_test.go:163

function    TestIndexReportsAMismatchAfterAGenerationChangeAsSuch
  internal/ingestion/forkrun/settings_fence_test.go:133

function    TestIndexReturnsTheGatewayCacheRefusals
  internal/ingestion/forkrun/sidecar_test.go:565

function    TestVisionLeaseOrderIsRunVisionTenant
  internal/ingestion/forkrun/vision_test.go:639, 651

function    TestIndexSettingsVerdictsAreRefusals
  internal/ingestion/forkrun/sidecar_test.go:426

function    TestEntriesHoldSharedAroundTheChild
  internal/ingestion/forkrun/exclusion_entries_test.go:332

function    TestIndexFencesAStaleVisionRange
  internal/ingestion/forkrun/settings_fence_test.go:107

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:278

function    runIndexUntilCancelled
  internal/ingestion/forkrun/sidecar_test.go:148

function    TestVisionSlotsAdmitConcurrentRanges
  internal/ingestion/forkrun/index_slots_test.go:320, 327

function    TestProcessSidecarWiresTheLLMCacheRoute
  internal/ingestion/forkrun/toc_test.go:516, 519

function    TestIndexRefusesWhatItCannotRunSafely
  internal/ingestion/forkrun/vision_test.go:770, 775

function    TestIndexCompensatesAMessageBearingFailure
  internal/ingestion/forkrun/failure_message_test.go:179

function    TestLostVisionLeaseStopsTheRange
  internal/ingestion/forkrun/vision_test.go:680

function    TestIndexNamesTheGatewayRefusal
  internal/ingestion/forkrun/sidecar_test.go:233

Showing 20 of 29; pass --limit to widen.

 succeeded in 537ms:

Callers of "ProcessSidecar.Enrich" (10):

method ProcessSidecar::Enrich (go) — internal/ingestion/forkrun/enrich.go:237
function    TestProcessSidecarEnrichAdmitsAnExistingVisionCollection
  internal/ingestion/forkrun/enrich_test.go:481, 488

function    TestEnrichHoldsTheTenantLockExclusive
  internal/ingestion/forkrun/slot_lock_test.go:307

function    TestProcessSidecarEnrichFencesTheSettings
  internal/ingestion/forkrun/enrich_test.go:509

function    TestEntriesHoldSharedAroundTheChild
  internal/ingestion/forkrun/exclusion_entries_test.go:336

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:283

function    TestProcessSidecarEnrichAdmitsTheWholeInventory
  internal/ingestion/forkrun/enrich_test.go:526

function    TestProcessSidecarEnrichRefusesTheCheckpoint
  internal/ingestion/forkrun/enrich_test.go:461

function    TestProcessSidecarEnrichCallsWithoutCompensation
  internal/ingestion/forkrun/enrich_test.go:443

function    TestEntriesTakeSharedBeforeTheirLeases
  internal/ingestion/forkrun/exclusion_entries_test.go:443

method      Enrich
  internal/ingestion/forkrun/enrich.go:30


 succeeded in 535ms:

Callers of "ProcessSidecar.Plan" (10):

method ProcessSidecar::Plan (go) — internal/ingestion/forkrun/sidecar.go:170
function    TestAnOrdinaryChildWaitsForTheLargeRun
  internal/ingestion/forkrun/exclusion_entries_test.go:610

function    TestManualPlanThroughTheRealSidecar
  internal/ingestion/forkrun/plan_manual_test.go:48

function    TestEntriesHoldSharedAroundTheChild
  internal/ingestion/forkrun/exclusion_entries_test.go:330

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:271

function    TestTheLargeRunWaitsForAnInFlightChild
  internal/ingestion/forkrun/exclusion_entries_test.go:662

method      Plan
  internal/ingestion/forkrun/enrichment.go:704

method      Plan
  internal/ingestion/forkrun/runner.go:49

method      Plan
  internal/ingestion/forkrun/record_manual_test.go:60

method      Plan
  internal/ingestion/forkrun/vision_replay_manual_test.go:119

method      Plan
  internal/ingestion/forkrun/exclusion_entries_test.go:140


 succeeded in 563ms:

Callers of "ProcessSidecar.VisualGraph" (3):

method ProcessSidecar::VisualGraph (go) — internal/ingestion/forkrun/visualgraph.go:163
function    TestVisualGraphSidecarStartFailureIsFailed
  internal/ingestion/forkrun/visualgraph_test.go:1175

method      VisualGraph
  internal/ingestion/service/fork_visual_graph.go:30

method      run
  internal/ingestion/forkrun/visualgraph_test.go:511


 succeeded in 596ms:

Callers of "ProcessSidecar.Canonical" (8):

method ProcessSidecar::Canonical (go) — internal/ingestion/forkrun/sidecar.go:186
function    TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand
  internal/ingestion/forkrun/lookahead_test.go:691

function    TestALookaheadBlockedAtSharedReturnsPreempted
  internal/ingestion/forkrun/exclusion_entries_test.go:928

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:274

function    TestARunStoppedWhileItsLookaheadIsBlockedReturns
  internal/ingestion/forkrun/exclusion_entries_test.go:976

method      Canonical
  internal/ingestion/forkrun/lookahead_test.go:630

method      Canonical
  internal/ingestion/forkrun/record_manual_test.go:64

method      Canonical
  internal/ingestion/forkrun/exclusion_entries_test.go:156

method      Canonical
  internal/ingestion/forkrun/runner.go:50


exec
/bin/bash -lc "rtk codegraph callees 'newForkRunner'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ChildExclusion.Exclusive'" in /home/jo/rf/ragflow_go-excl
 succeeded in 620ms:

Callers of "ChildExclusion.Shared" (9):

method ChildExclusion::Shared (go) — internal/ingestion/forkrun/exclusion.go:59
function    TestChildExclusionWaitReturnsALostLease
  internal/ingestion/forkrun/exclusion_test.go:287

function    TestALargeRunBlockedAtExclusiveEndsWithItsContext
  internal/ingestion/forkrun/exclusion_entries_test.go:737

function    takeShared
  internal/ingestion/forkrun/exclusion_test.go:45

function    TestChildExclusionExclusiveWaitsForEveryHolder
  internal/ingestion/forkrun/exclusion_test.go:114, 115

method      Canonical
  internal/ingestion/forkrun/sidecar.go:187

method      VisualGraph
  internal/ingestion/forkrun/visualgraph.go:172

method      Enrich
  internal/ingestion/forkrun/enrich.go:241

method      Index
  internal/ingestion/forkrun/sidecar.go:212

method      Plan
  internal/ingestion/forkrun/sidecar.go:171


 succeeded in 644ms:

Callers of "Runner.Run" — 2 distinct definitions (narrow with --file):

method Runner::Run (go) — internal/agent/canvas/runner.go:260 (20 of 40):

function    TestRunnerUsesSessionMetadata
  internal/agent/canvas/runner_cancel_test.go:40

function    TestNoIndexStartsAfterAnOriginRecordedBeforeItsAdmission
  internal/ingestion/forkrun/lookahead_test.go:749

function    TestAPoolCancelledCanonicalIsNeverTheReturnedError
  internal/ingestion/forkrun/lookahead_test.go:502

function    TestASlowSlotTryNeverDelaysTheOrigin
  internal/ingestion/forkrun/lookahead_test.go:864

function    TestRunnerFailsClosedOnRefusedStage
  internal/ingestion/forkrun/runner_test.go:427

function    TestRunnerFailsWithTheForksMessageWhenItPlansNoTask
  internal/ingestion/forkrun/runner_test.go:451

function    TestLookaheadWithoutAFreeSlotRunsTodaysInterleaving
  internal/ingestion/forkrun/lookahead_test.go:315

function    TestRunnerReadsAvailabilityPerRange
  internal/ingestion/forkrun/runner_test.go:470

function    TestALostRunLeaseIsNotLoggedAsASlotLapse
  internal/ingestion/forkrun/lookahead_test.go:969

function    TestIndexErrorKillsTheLookaheadAndIsReturned
  internal/ingestion/forkrun/lookahead_test.go:433

function    TestASlotTryErrorRunsTodaysInterleaving
  internal/ingestion/forkrun/lookahead_test.go:529

function    TestRunnerPurgesAPriorRunOnlyAfterAdmission
  internal/ingestion/forkrun/runner_test.go:582

function    TestRunnerCountsTheTOCChunkOfEachRangeThatHasOne
  internal/ingestion/forkrun/toc_test.go:212, 233

function    TestRunnerParentContextCancelsManagedRun
  internal/agent/canvas/runner_cancel_test.go:60

function    TestRunnerRedactsInternalRunError
  internal/agent/canvas/run_error_test.go:36

function    TestRunnerDropsEventsAfterConsumerCancellation
  internal/agent/canvas/runner_cancel_test.go:133

function    TestForkSeesTheLegacyParserIDOfABuiltinAlias
  internal/ingestion/forkrun/runner_test.go:693

function    runFailedRange
  internal/ingestion/forkrun/failure_message_test.go:33

function    TestRunnerReportsLLMCacheFailures
  internal/ingestion/forkrun/toc_test.go:367, 391, 401, 412, 426

function    TestRunnerEmitsCancelledEvent
  internal/agent/canvas/runner_cancel_test.go:75

Showing 20 of 40; pass --limit to widen.

method Runner::Run (go) — internal/ingestion/forkrun/runner.go:259 (20 of 42):

function    TestRunnerStopOrLostLeaseDuringTheGateWait
  internal/ingestion/forkrun/large_source_test.go:201

function    TestRunnerRefusesACustomPipelineFirst
  internal/ingestion/forkrun/runner_test.go:641, 650

function    TestRunnerAdmitsTheNonPDFSentinelForVision
  internal/ingestion/forkrun/vision_test.go:113, 126

function    TestRunnerReadsASmallSourceWithoutTheGate
  internal/ingestion/forkrun/large_source_test.go:115

function    TestAFailedRerunIsTheOrigin
  internal/ingestion/forkrun/budget_test.go:693

function    TestALookaheadBlockedAtSharedReturnsPreempted
  internal/ingestion/forkrun/exclusion_entries_test.go:933

function    TestGatedSourceRunsTodaysInterleaving
  internal/ingestion/forkrun/lookahead_test.go:398

function    TestRunHoldsExclusiveInsideTheGateAroundALargeSource
  internal/ingestion/forkrun/exclusion_entries_test.go:544

function    TestRunnerHoldsTheGateAroundALargeSource
  internal/ingestion/forkrun/large_source_test.go:133

function    TestAdmitModelsIsSharedByRunAndRequest
  internal/ingestion/forkrun/admit_test.go:149, 171

function    TestRunnerPurgesAPriorRunOnlyAfterAdmission
  internal/ingestion/forkrun/runner_test.go:562, 574

function    TestRunnerVisionRangesCarryTheVisionInputs
  internal/ingestion/forkrun/vision_test.go:57

function    TestEveryRunEntersTheChildBudget
  internal/ingestion/forkrun/budget_test.go:797

function    TestAnIndependentErrorRacingAPreemptIsTheOrigin
  internal/ingestion/forkrun/budget_test.go:719

function    TestManualReplayTheOracleRange
  internal/ingestion/forkrun/vision_replay_manual_test.go:426

function    TestRunnerRefusesTOCBeforeTheLedger
  internal/ingestion/forkrun/toc_test.go:293

function    TestRunnerRefusesVisionBeforeTheLedger
  internal/ingestion/forkrun/vision_test.go:223, 230

function    TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome
  internal/ingestion/forkrun/lookahead_test.go:667

function    TestRunnerTOCRangesCarryTheChatModel
  internal/ingestion/forkrun/toc_test.go:151

function    TestRunnerWaitsForTheGateThenProceeds
  internal/ingestion/forkrun/large_source_test.go:158

Showing 20 of 42; pass --limit to widen.

exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.Index'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.Enrich'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.Plan'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.VisualGraph'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.Canonical'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ChildExclusion.Shared'" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'Runner.Run'" in /home/jo/rf/ragflow_go-excl
 succeeded in 485ms:

Callees of "ChildExclusion.Exclusive" (7):

method ChildExclusion::Exclusive (go) — internal/ingestion/forkrun/exclusion.go:101
function    Info
  internal/common/logger.go:274

method      wait
  internal/ingestion/forkrun/exclusion.go:138

method      broadcast
  internal/ingestion/forkrun/exclusion.go:158

method      dropPending
  internal/ingestion/forkrun/exclusion.go:163

struct      exclusiveOwnerKey [instantiates]
  internal/ingestion/forkrun/exclusion.go:46

struct      exclusiveOwner [instantiates]
  internal/ingestion/forkrun/exclusion.go:44

variable    errNoChildExclusion [references]
  internal/ingestion/forkrun/exclusion.go:50


 succeeded in 590ms:

Callees of "newForkRunner" (20 of 31):

function newForkRunner (go) — internal/ingestion/service/fork_document.go:54
function    GetStorageFactory
  internal/storage/storage_factory.go:40

function    LoadFactoryCatalog
  internal/ingestion/forkrun/factorycatalog.go:39

function    NewDocumentService
  internal/service/document/document.go:58

function    GetConfig
  internal/server/config.go:176

function    NewChildExclusion
  internal/ingestion/forkrun/exclusion.go:52

function    Get
  internal/engine/kvrocks/redis.go:224

function    NewSystemSettingsDAO
  internal/dao/system_settings.go:31

function    NewChildBudget
  internal/ingestion/forkrun/budget.go:38

function    NewTaskDAO
  internal/dao/task.go:32

function    ProcessLimits
  internal/ingestion/forkrun/sidecar.go:67

function    NewForkModels
  internal/ingestion/service/fork_document.go:148

function    Get
  internal/engine/global.go:105

method      Remove
  internal/storage/types.go:77

method      GetStorage
  internal/storage/storage_factory.go:143

method      Endpoint
  internal/server/config/doc_engine_config.go:94

method      GetQdrantConfig
  internal/server/config/doc_engine_config.go:141

method      NewLock
  internal/engine/kvrocks/redis.go:1004

method      GetForkSidecarConfig
  internal/server/config/fork_sidecar_config.go:910

method      Enabled
  internal/server/config/fork_sidecar_config.go:353

struct      ProcessSidecar [instantiates]
  internal/ingestion/forkrun/sidecar.go:136

Showing 20 of 31; pass --limit to widen.

 succeeded in 568ms:

Callees of "ProcessSidecar.Index" (20 of 26):

method ProcessSidecar::Index (go) — internal/ingestion/forkrun/sidecar.go:204
function    checkTOCResult
  internal/ingestion/forkrun/sidecar.go:437

function    Warn
  internal/common/logger.go:314

function    checkSettingsGeneration
  internal/ingestion/forkrun/sidecar.go:415

function    LeaseLost
  internal/ingestion/forkrun/lease.go:60

function    leaseError
  internal/ingestion/forkrun/sidecar.go:594

function    CallIndex
  internal/visioncanonical/index.go:182

method      CacheRefusals
  internal/ingestion/forkindex/llmcache.go:124

method      AdmittedTOCID
  internal/ingestion/forkindex/toc.go:282

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

method      newGateway
  internal/ingestion/forkrun/sidecar.go:466

method      holdTenant
  internal/ingestion/forkrun/sidecar.go:360

method      Compensate
  internal/ingestion/forkindex/state.go:252

method      earlySettingsCheck
  internal/ingestion/forkrun/sidecar.go:551

method      BackendFailure
  internal/ingestion/forkindex/gateway.go:575

method      Stop
  internal/ingestion/forkindex/gateway.go:359

method      SharedRefusal
  internal/ingestion/forkindex/gateway.go:484

method      Refusal
  internal/ingestion/forkindex/gateway.go:468

method      Shared
  internal/ingestion/forkrun/slot_lock.go:52

struct      SlotLock [instantiates]
  internal/ingestion/forkrun/slot_lock.go:38

constant    VisionRuntimeLease [references]
  internal/ingestion/forkrun/sidecar.go:80

Showing 20 of 26; pass --limit to widen.

 succeeded in 591ms:

Callees of "ProcessSidecar.Enrich" (20 of 25):

method ProcessSidecar::Enrich (go) — internal/ingestion/forkrun/enrich.go:237
function    CallEnrich
  internal/visioncanonical/enrich.go:124

function    NewClient
  internal/engine/qdrant/connector.go:60

function    Warn
  internal/common/logger.go:314

function    documentPointIDs
  internal/ingestion/forkrun/enrich.go:342

function    New
  internal/ingestion/forkindex/gateway.go:273

function    checkSettingsGeneration
  internal/ingestion/forkrun/sidecar.go:415

function    leaseError
  internal/ingestion/forkrun/sidecar.go:594

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

method      visionSettingsGate
  internal/ingestion/forkrun/sidecar.go:507

method      Exclusive
  internal/ingestion/forkrun/slot_lock.go:111

method      tenantLock
  internal/ingestion/forkrun/sidecar.go:349

method      BackendFailure
  internal/ingestion/forkindex/gateway.go:575

method      Stop
  internal/ingestion/forkindex/gateway.go:359

method      Refusal
  internal/ingestion/forkindex/gateway.go:468

method      CollectionExists
  internal/engine/qdrant/vision.go:38

method      Stamp
  internal/ingestion/forkindex/enrichment.go:176

struct      Scope [instantiates]
  internal/engine/qdrant/storage.go:14

struct      EnrichmentAttempt [instantiates]
  internal/ingestion/forkindex/enrichment.go:34

struct      Attempt [instantiates]
  internal/ingestion/forkindex/gateway.go:100

struct      VisionAttempt [instantiates]
  internal/ingestion/forkrun/runner.go:94

Showing 20 of 25; pass --limit to widen.

 succeeded in 493ms:

Callees of "ChildExclusion.Shared" (7):

method ChildExclusion::Shared (go) — internal/ingestion/forkrun/exclusion.go:59
function    Info
  internal/common/logger.go:274

method      wait
  internal/ingestion/forkrun/exclusion.go:138

method      broadcast
  internal/ingestion/forkrun/exclusion.go:158

method      largeDocID
  internal/ingestion/forkrun/exclusion.go:174

struct      exclusiveOwnerKey [instantiates]
  internal/ingestion/forkrun/exclusion.go:46

struct      childHolder [instantiates]
  internal/ingestion/forkrun/exclusion.go:40

variable    errNoChildExclusion [references]
  internal/ingestion/forkrun/exclusion.go:50


 succeeded in 561ms:

Callees of "ProcessSidecar.Plan" (4):

method ProcessSidecar::Plan (go) — internal/ingestion/forkrun/sidecar.go:170
function    CallPlan
  internal/visioncanonical/plan.go:117

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

struct      PlanResult [references]
  internal/visioncanonical/plan.go:86

struct      PlanRequest [references]
  internal/visioncanonical/plan.go:20


 succeeded in 545ms:

Callees of "ProcessSidecar.Canonical" (5):

method ProcessSidecar::Canonical (go) — internal/ingestion/forkrun/sidecar.go:186
function    Call
  internal/visioncanonical/caller.go:31

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

constant    CanonicalWorkdirEnv [references]
  internal/ingestion/forkrun/sidecar.go:181

struct      Expected [references]
  internal/visioncanonical/transport.go:91

struct      Result [references]
  internal/visioncanonical/transport.go:67


 succeeded in 574ms:

Callees of "ProcessSidecar.VisualGraph" (20 of 40):

method ProcessSidecar::VisualGraph (go) — internal/ingestion/forkrun/visualgraph.go:163
function    Warn
  internal/common/logger.go:314

function    visualGraphFailure
  internal/ingestion/forkrun/visualgraph.go:297

function    TenantCollection
  internal/ingestion/forkrun/sidecar.go:110

function    New
  internal/ingestion/forkindex/gateway.go:273

function    CallVisualGraph
  internal/visioncanonical/visualgraph.go:154

function    visualGraphServer
  internal/ingestion/forkrun/visualgraph.go:290

function    checkSettingsGeneration
  internal/ingestion/forkrun/sidecar.go:415

function    LeaseLost
  internal/ingestion/forkrun/lease.go:60

method      Superseded
  internal/ingestion/forkindex/visualgraph.go:212

method      lost
  internal/ingestion/forkrun/visualgraph.go:420

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

method      releaseHold
  internal/ingestion/forkrun/visualgraph.go:427

method      alive [references]
  internal/ingestion/forkrun/visualgraph.go:408

method      refusal
  internal/ingestion/forkrun/visualgraph.go:399

method      WipeVisualGraph
  internal/ingestion/forkrun/visualgraph.go:147

method      tenantLock
  internal/ingestion/forkrun/sidecar.go:349

method      BackendFailure
  internal/ingestion/forkindex/gateway.go:575

method      Stop
  internal/ingestion/forkindex/gateway.go:359

method      Refusal
  internal/ingestion/forkindex/gateway.go:468

method      Mutated
  internal/ingestion/forkindex/visualgraph.go:208

Showing 20 of 40; pass --limit to widen.

 succeeded in 527ms:

Callees of "Runner.Run" — 2 distinct definitions (narrow with --file):

method Runner::Run (go) — internal/agent/canvas/runner.go:260 (20 of 21):

function    FirstUserFillUpInterrupt
  internal/agent/canvas/interrupt_resume.go:335

function    nowUnix
  internal/agent/canvas/runner.go:497

function    ExtractInterruptContexts
  internal/agent/canvas/interrupt_resume.go:246

function    IsInterruptError
  internal/agent/canvas/interrupt_resume.go:210

function    pushErr
  internal/agent/canvas/runner.go:465

function    Info
  internal/common/logger.go:274

function    safeEventJSON
  internal/agent/canvas/runner.go:481

function    formatInterruptContexts
  internal/agent/canvas/interrupt_resume.go:348

function    FirstInterruptID
  internal/agent/canvas/interrupt_resume.go:307

function    GenerateToken
  internal/common/token.go:139

function    push
  internal/agent/canvas/runner.go:460

function    safeInvoke
  internal/agent/canvas/runner.go:400

function    Error
  internal/common/logger.go:295

function    RootInterruptID
  internal/agent/canvas/interrupt_resume.go:321

function    runErrorEvent
  internal/agent/canvas/run_error.go:54

method      saveInterruptID
  internal/agent/canvas/runner.go:227

method      getInterruptID
  internal/agent/canvas/runner.go:239

struct      WaitingForUserEvent [instantiates]
  internal/agent/canvas/runner.go:134

struct      RunEvent [instantiates, references]
  internal/agent/canvas/runner.go:81

type_alias  CancelledEvent [instantiates]
  internal/agent/canvas/runner.go:149

Showing 20 of 21; pass --limit to widen.

method Runner::Run (go) — internal/ingestion/forkrun/runner.go:259 (10):

function    holdLargeSource
  internal/ingestion/forkrun/large_source.go:45

function    refuseCustomPipeline
  internal/ingestion/forkrun/admit.go:146

function    leaseError
  internal/ingestion/forkrun/sidecar.go:594

method      TenantDefaults
  internal/ingestion/forkrun/runner.go:116

method      run
  internal/ingestion/forkrun/runner.go:301

method      Profile
  internal/ingestion/forkrun/runner.go:114

method      ChildExclusion
  internal/ingestion/forkrun/sidecar.go:168

interface   Progress [references]
  internal/ingestion/forkrun/runner.go:169

struct      Output [references]
  internal/ingestion/forkrun/runner.go:239

struct      Input [references]
  internal/ingestion/forkrun/runner.go:228


mcp: serena/initial_instructions started
mcp: serena/initial_instructions (completed)
exec
/bin/bash -lc 'rtk git diff ef377c8cc..HEAD -- internal/ingestion/forkrun/sidecar.go internal/ingestion/forkrun/enrich.go internal/ingestion/forkrun/visualgraph.go internal/ingestion/forkrun/runner.go internal/ingestion/service/fork_document.go docs/develop/go_lab_rebase_prompt.md' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
docs/develop/go_lab_rebase_prompt.md        | 33 ++++++++++++++++++++++++-----
 internal/ingestion/forkrun/enrich.go        |  9 +++++++-
 internal/ingestion/forkrun/runner.go        | 17 ++++++++++++++-
 internal/ingestion/forkrun/sidecar.go       | 29 +++++++++++++++++++++++--
 internal/ingestion/forkrun/visualgraph.go   | 16 +++++++++++++-
 internal/ingestion/service/fork_document.go |  1 +
 6 files changed, 95 insertions(+), 10 deletions(-)

Changes:

docs/develop/go_lab_rebase_prompt.md
  @@ -1514,7 +1514,7 @@ effect it has is replaced by a named adapter; no adapter reimplements an algorit
  -  until it returns (plan, row and publish). The order is run lease, this gate, `fork_vision_runtime`, tenant lock. A
  +  until it returns (plan, row and publish). The order is run lease, this gate, the child exclusion, `fork_vision_runtime`, tenant lock. A
     timeout or a held gate is `ErrLargeSourceBusy` before any read or fork-output write; a backfill
     leaves its marker uncounted for it (`ResolveMarker`, before the exhaustion case). Both paths
     return every error through `leaseError` on the gate's context, so a lost gate is a lost lease,
  @@ -1536,10 +1536,11 @@ effect it has is replaced by a named adapter; no adapter reimplements an algorit
  -  (pool still live) is logged. The order is run lease, large-source gate, then a look-ahead slot
  -  or `fork_vision_runtime` and the tenant lock: a slot is held only around one canonical call (the
  -  child and its object writes), never while another lock is acquired, and index locks are never
  -  taken under a slot. A plan whose ranges share a page or a
  +  (pool still live) is logged. The order is run lease, large-source gate, then [for a look-ahead
  +  call: the budget grant, then a look-ahead slot], then the child exclusion, then
  +  `fork_vision_runtime` and the tenant lock: a slot is held only around one canonical call (the
  +  child and its object writes), never while a Kvrocks lock is acquired (the process-local child
  +  exclusion is taken under it), and index locks are never taken under a slot. A plan whose ranges share a page or a
     start page, a source under the large-source gate, no lock, K 1 or C 0 run today's loop with no
     look-ahead at all. Pins (mutation-checked): `lookahead_test.go` (forkrun),
     `TestForkSidecarCanonicalLookahead` (config).
  @@ -1552,6 +1553,28 @@ effect it has is replaced by a named adapter; no adapter reimplements an algorit
  +- Child exclusion (operator, 2026-11-11, P5 U2, "exclusive now, adaptive later";
  +  `p5_u2_exclusive_large_design.md` v2). A large document's parse run is exclusive: no other
  +  sidecar child of the ingestor overlaps its source read or any of its children. The ingestor's one
  +  `ProcessSidecar` carries one process-local `forkrun.ChildExclusion` (`exclusion.go`, required: a
  +  nil lock fails every call and every large run with `errNoChildExclusion`, never a no-op). Every
  +  spawn entry (`Plan`, `Canonical`, `Index`, `Enrich`, `VisualGraph`) holds it shared from before
  +  any Kvrocks lease until its child returned (shared outlives the vision lease and the tenant
  +  lock); `Runner.Run` holds it exclusive around a document above `largeSource`, taken after the
  +  large-source gate and before the source read, released before the gate; its own plan, canonical
  +  and index children pass under the owner the run's context carries. A pending exclusive blocks
  +  new shared takes (the children in flight drain, the large run starts next); a cancelled pending
  +  exclusive clears that at once. The lock's waits end with the caller's context: a lost lease is
  +  `errLeaseLost` alone (never a user stop), a stop is `context.Canceled`, a preempted look-ahead is
  +  `context.Canceled` with `errPreempted` in the chain (rerun as the head). `VisualGraph` classifies
  +  a wait error as `lease_lost` or `shutdown`, never `failed`. Accepted exception: a large
  +  document's backfill `Queue` plans under shared only, holding the gate. The lock order is run
  +  lease → large-source gate → [budget grant, look-ahead slot] → child exclusion (exclusive for a
  +  large `Run`, shared for every spawn) → `fork_vision_runtime` → tenant lock; the enrichment row
  +  lease and the `forkvg_<kb>` build lease are the callers' contexts, taken before shared. Not
  +  reached: `--fork-abstain` (a separate process, excluded by procedure) and the API's pools
  +  (another container). No new number: `largeSource` 128 MiB stays. Pins (mutation-checked):
  +  `exclusion_test.go`, `exclusion_entries_test.go` (forkrun).
   - Named refusals (D-1). The sidecar's `failure_code` reduces every failure to class and module
     by design (no fork exception text crosses the boundary), so Go names the reason itself. The
     gateway keeps its first admission refusal (403, 405, 413, 404; never 409, 500 or 502) as
  +28 -5

internal/ingestion/forkrun/enrich.go
  @@ -231,11 +231,18 @@ func (enrichmentCheckpoint) SetChunkIDs(context.Context, string, *string) error
  -// failures before the call; the call's own outcome is in EnrichCall.
  +// failures before the call; the call's own outcome is in EnrichCall. The
  +// child exclusion is held shared from before the point reads until the call
  +// returned, so it outlives the tenant lock.
   func (p *ProcessSidecar) Enrich(ctx context.Context, request visioncanonical.EnrichRequest, attempt EnrichAttempt) (*EnrichCall, error) {
   	if (attempt.VLM != nil) != (request.VLMModelConfig != nil) {
   		return nil, errors.New("enrich: the request and the attempt disagree on the VLM model")
   	}
  +	releaseShared, err := p.Exclusion.Shared(ctx, "enrich", attempt.DocID)
  +	if err != nil {
  +		return nil, err
  +	}
  +	defer releaseShared()
   	client, err := qdrant.NewClient(p.QdrantURL, p.HTTPClient)
   	if err != nil {
   		return nil, err
  +8 -1

internal/ingestion/forkrun/runner.go
  @@ -252,7 +252,10 @@ type Output struct {
  -// read and run under the large-source gate, waiting up to LargeSourceWait.
  +// read and run under the large-source gate, waiting up to LargeSourceWait,
  +// and under the process's child exclusion, taken after the gate and released
  +// before it: no other sidecar child of this process overlaps its source read
  +// or its own children (operator decision 2026-11-11).
   func (r *Runner) Run(ctx context.Context, in Input, progress Progress) (*Output, error) {
   	if in.Task == nil || in.Task.PipelineLogID == nil || *in.Task.PipelineLogID == "" {
   		return nil, errors.New("fork profile: task has no run identity")
  @@ -276,6 +279,18 @@ func (r *Runner) Run(ctx context.Context, in Input, progress Progress) (*Output,
  +	if doc.Size > largeSource {
  +		owner, ok := r.Sidecar.(interface{ ChildExclusion() *ChildExclusion })
  +		if !ok {
  +			return nil, errNoChildExclusion
  +		}
  +		held, releaseExclusive, err := owner.ChildExclusion().Exclusive(gated, doc.ID)
  +		if err != nil {
  +			return nil, leaseError(gated, err)
  +		}
  +		defer releaseExclusive()
  +		gated = held
  +	}
   	// The gate's context is a child of ctx: a lost gate ends a call with a
   	// bare context.Canceled, which must not read as a user stop.
   	out, err := r.run(gated, in, profile, progress)
  +16 -1

internal/ingestion/forkrun/sidecar.go
  @@ -130,10 +130,15 @@ var ErrSettingsChanged = errors.New("dataset vision settings changed during the
  -// a forkindex gateway on a loopback port for the call's duration.
  +// a forkindex gateway on a loopback port for the call's duration. Every call
  +// holds Exclusion shared around its child, before any Kvrocks lease
  +// (exclusion.go, rebase invariant L26).
   type ProcessSidecar struct {
   	Command visioncanonical.Command
   	Limits  Limits
  +	// Exclusion is the process's child exclusion, required: without it every
  +	// call fails before its child.
  +	Exclusion *ChildExclusion
   	// Gateway collaborators.
   	QdrantURL  string
   	HTTPClient *http.Client
  @@ -158,7 +163,16 @@ type ProcessSidecar struct {
  +// ChildExclusion is the process's child exclusion, which Runner.Run holds
  +// exclusive around a large document.
  +func (p *ProcessSidecar) ChildExclusion() *ChildExclusion { return p.Exclusion }
  +
   func (p *ProcessSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
  +	release, err := p.Exclusion.Shared(ctx, "plan", request.Scope.DocID)
  +	if err != nil {
  +		return nil, err
  +	}
  +	defer release()
   	return visioncanonical.CallPlan(ctx, p.Command, request, p.Limits.Plan)
   }
   
  @@ -170,6 +184,11 @@ const CanonicalWorkdirEnv = "FORK_CANONICAL_WORKDIR"
  +	release, err := p.Exclusion.Shared(ctx, "canonical", expected.Scope.DocID)
  +	if err != nil {
  +		return nil, err
  +	}
  +	defer release()
   	command := p.Command
   	if workdir != "" {
   		command.Env = append(append(make([]string, 0, len(p.Command.Env)+1), p.Command.Env...), CanonicalWorkdirEnv+"="+workdir)
  @@ -180,7 +199,8 @@ func (p *ProcessSidecar) Canonical(ctx context.Context, request []byte, expected
  -// vision runtime lease before the tenant lock, under one cancel context.
  +// vision runtime lease before the tenant lock, under one cancel context; the
  +// child exclusion is held shared before either, and outlives both.
   func (p *ProcessSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
   	vision := attempt.Vision
   	if (vision != nil) != (request.VisionModelConfig != nil) {
  @@ -189,6 +209,11 @@ func (p *ProcessSidecar) Index(ctx context.Context, request visioncanonical.Inde
  +	releaseShared, err := p.Exclusion.Shared(ctx, "index", attempt.DocID)
  +	if err != nil {
  +		return nil, err
  +	}
  +	defer releaseShared()
   	runCtx := ctx
   	if vision != nil {
   		if p.VisionLock == nil {
  +27 -2

internal/ingestion/forkrun/visualgraph.go
  @@ -157,7 +157,9 @@ type visualGraphWiper interface {
  -// set.
  +// set. The child exclusion is held shared from before the build lease until
  +// the call returned; a wait ended by the build lease is lease_lost, by a stop
  +// shutdown, as after the call.
   func (p *ProcessSidecar) VisualGraph(ctx context.Context, in VisualGraphInput) (VisualGraphRun, error) {
   	run := VisualGraphRun{Outcome: VisualGraphFailed}
   	wiper, ok := in.Engine.(visualGraphWiper)
  @@ -167,6 +169,18 @@ func (p *ProcessSidecar) VisualGraph(ctx context.Context, in VisualGraphInput) (
  +	releaseShared, err := p.Exclusion.Shared(ctx, "visual_graph", in.KBID)
  +	switch {
  +	case errors.Is(err, errNoChildExclusion):
  +		return run, err
  +	case LeaseLost(ctx, err):
  +		run.Outcome = VisualGraphLeaseLost
  +		return run, errors.Join(errLeaseLost, err)
  +	case err != nil:
  +		run.Outcome = VisualGraphShutdown
  +		return run, fmt.Errorf("visual graph build stopped: %w", err)
  +	}
  +	defer releaseShared()
   	collection := TenantCollection(in.TenantID)
   	lease := &vgLease{build: ctx, lock: p.tenantLock(collection), fence: func(held context.Context) error {
   		return checkSettingsGeneration(held, IndexAttempt{SettingsGeneration: in.SettingsGeneration,
  +15 -1

internal/ingestion/service/fork_document.go
  @@ -92,6 +92,7 @@ func newForkRunner() (*forkrun.Runner, error) {
  +		Exclusion:  forkrun.NewChildExclusion(),
   		QdrantURL:  qdrant.Endpoint(),
   		HTTPClient: &http.Client{Timeout: 120 * time.Second},
   		State:      forkindex.SQLStateStore{DB: dao.DB, DAO: dao.NewSystemSettingsDAO()},
  +1 -0

mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: serena/find_referencing_symbols started
exec
/bin/bash -lc "rtk rg -n -A 9 'ProcessSidecar\\s*\\{' --glob '*.go'" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
31 matches in 16 files:

internal/forkeval/abstain/wire.go:123:process := &forkrun.ProcessSidecar{
internal/forkeval/abstain/wire.go-124-Command: visioncanonical.Command{Executable: sidecar.Python, Args: []string{"...
internal/forkeval/abstain/wire.go-125-Env: sidecar.Env, Dir: sidecar.Dir},
internal/forkeval/abstain/wire.go-126-Limits:     forkrun.ProcessLimits(),
internal/forkeval/abstain/wire.go-127-QdrantURL:  qdrantURL,
internal/forkeval/abstain/wire.go-128-HTTPClient: &http.Client{Timeout: 120 * time.Second},
internal/forkeval/abstain/wire.go-129-State:      forkindex.SQLStateStore{DB: db, DAO: dao.NewSystemSettingsDAO()},
internal/forkeval/abstain/wire.go-130-Tasks:      forkindex.SQLTaskCheckpoint{DB: db, DAO: dao.NewTaskDAO()},
internal/forkeval/abstain/wire.go-131-// Neither attempt admits a delete; a reach is a wiring bug.
internal/forkeval/abstain/wire.go-132-RemoveObj: func(context.Context, string, string) error {
internal/forkeval/abstain/wire_test.go:219:func processSidecar(t *testing.T, mode string) *forkrun.ProcessSidecar {
internal/forkeval/abstain/wire_test.go-220-t.Helper()
internal/forkeval/abstain/wire_test.go-221-executable, err := os.Executable()
internal/forkeval/abstain/wire_test.go-222-if err != nil {
internal/forkeval/abstain/wire_test.go-223-t.Fatal(err)
internal/forkeval/abstain/wire_test.go-224-}
internal/forkeval/abstain/wire_test.go-225-upstream := httptest.NewServer(http.NotFoundHandler())
internal/forkeval/abstain/wire_test.go-226-t.Cleanup(upstream.Close)
internal/forkeval/abstain/wire_test.go:227:return &forkrun.ProcessSidecar{Command: visioncanonical.Command{Executable: e...
internal/forkeval/abstain/wire_test.go-228-Args: []string{"-test.run=^TestAbstainCommandHelperProcess$"}, Env: []string{...
internal/forkeval/abstain/wire_test.go-229-Limits: forkrun.Limits{Abstain: forkrun.SidecarLimits(time.Minute)}, QdrantUR...
internal/forkeval/abstain/wire_test.go-230-State: noState{}, RemoveObj: func(context.Context, string, string) error {
internal/forkeval/abstain/wire_test.go-231-t.Error("an abstain call removed an object")
internal/forkeval/abstain/wire_test.go-232-return nil
internal/forkeval/abstain/wire_test.go-233-}, StopTimeout: 5 * time.Second}
internal/forkeval/abstain/wire_test.go-234-}
internal/forkeval/abstain/wire_test.go-235-
internal/forkeval/abstain/wire_test.go-236-// AX-23: an export whose sidecar asks the dry-run gateway for a write is
internal/ingestion/forkrun/abstain_test.go:93:func abstainProcess(t *testing.T, mode string, q http.Handler) *ProcessSidecar {
internal/ingestion/forkrun/abstain_test.go-94-t.Helper()
internal/ingestion/forkrun/abstain_test.go-95-executable, err := os.Executable()
internal/ingestion/forkrun/abstain_test.go-96-if err != nil {
internal/ingestion/forkrun/abstain_test.go-97-t.Fatal(err)
internal/ingestion/forkrun/abstain_test.go-98-}
internal/ingestion/forkrun/abstain_test.go-99-upstream := httptest.NewServer(q)
internal/ingestion/forkrun/abstain_test.go-100-t.Cleanup(upstream.Close)
internal/ingestion/forkrun/abstain_test.go:101:return &ProcessSidecar{Command: visioncanonical.Command{Executable: executabl...
internal/ingestion/forkrun/abstain_test.go-102-Env: []string{abstainHelperEnv + "=" + mode}}, Limits: Limits{Abstain: testIn...
internal/ingestion/forkrun/abstain_test.go-103-HTTPClient: upstream.Client(), State: noState{}, Tasks: noTasks{},
internal/ingestion/forkrun/abstain_test.go-104-RemoveObj:      func(context.Context, string, string) error { t.Error("an abs...
internal/ingestion/forkrun/abstain_test.go-105-CollectionLock: func(string, time.Duration) Lock { return failLock{t} },
internal/ingestion/forkrun/abstain_test.go-106-VisionLock:     func(string, time.Duration) Lock { return failLock{t} }, Stop...
internal/ingestion/forkrun/abstain_test.go-107-}
internal/ingestion/forkrun/abstain_test.go-108-
internal/ingestion/forkrun/abstain_test.go-109-// AG-5, AG-2 (export): the export call reads through the dry-run attempt
internal/ingestion/forkrun/abstain_test.go-110-// (the scroll reaches Qdrant with no text id set) without the tenant lock; a
internal/ingestion/forkrun/enrich_test.go:402:func enrichProcess(t *testing.T, mode string, q http.Handler) *ProcessSidecar {
internal/ingestion/forkrun/enrich_test.go-403-t.Helper()
internal/ingestion/forkrun/enrich_test.go-404-executable, err := os.Executable()
internal/ingestion/forkrun/enrich_test.go-405-if err != nil {
internal/ingestion/forkrun/enrich_test.go-406-t.Fatal(err)
internal/ingestion/forkrun/enrich_test.go-407-}
internal/ingestion/forkrun/enrich_test.go-408-upstream := httptest.NewServer(q)
internal/ingestion/forkrun/enrich_test.go-409-t.Cleanup(upstream.Close)
internal/ingestion/forkrun/enrich_test.go-410-lock := &flakyLock{}
internal/ingestion/forkrun/enrich_test.go-411-lock.renew.Store(true)
internal/ingestion/forkrun/enrich_test.go:413:return &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonic...
internal/ingestion/forkrun/enrich_test.go-414-Env: []string{enrichHelperEnv + "=" + mode}}, Limits: Limits{Enrich: limits},...
internal/ingestion/forkrun/enrich_test.go-415-State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, ...
internal/ingestion/forkrun/enrich_test.go-416-CollectionLock: func(string, time.Duration) Lock { return lock }, LockTTL: ti...
internal/ingestion/forkrun/enrich_test.go-417-}
internal/ingestion/forkrun/enrich_test.go-418-
internal/ingestion/forkrun/enrich_test.go-419-func enrichRequestAttempt(written *[]string) (visioncanonical.EnrichRequest, ...
internal/ingestion/forkrun/enrich_test.go-420-scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Ge...
internal/ingestion/forkrun/enrich_test.go-421-request := visioncanonical.EnrichRequest{Schema: visioncanonical.EnrichSchema...
internal/ingestion/forkrun/enrich_test.go-422-Profile: visioncanonical.Profile, Task: json.RawMessage(`{}`), Collection: "r...
internal/.../forkrun/exclusion_entries_test.go:75:func entrySidecar(lock *ChildExclusion, reg *memLocks, command visioncanonica...
internal/.../forkrun/exclusion_entries_test.go:76:return &ProcessSidecar{Exclusion: lock, Command: command,
internal/.../forkrun/exclusion_entries_test.go-77-Limits:    Limits{Plan: testLimits(), Canonical: testLimits(), Index: testInd...
internal/.../forkrun/exclusion_entries_test.go-78-QdrantURL: qdrantURL, HTTPClient: http.DefaultClient, State: noState{}, Tasks...
internal/.../forkrun/exclusion_entries_test.go-79-RemoveObj:      func(context.Context, string, string) error { return nil },
internal/.../forkrun/exclusion_entries_test.go-80-CollectionLock: func(key string, _ time.Duration) Lock { return reg.lock(key,...
internal/.../forkrun/exclusion_entries_test.go-81-VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key,...
internal/.../forkrun/exclusion_entries_test.go-82-LockTTL:        time.Minute, LockRenewEvery: 10 * time.Second, StopTimeout: 5...
internal/.../forkrun/exclusion_entries_test.go-83-}
internal/.../forkrun/exclusion_entries_test.go-84-
internal/.../forkrun/exclusion_entries_test.go-85-// planInputs is a valid plan request of the fixture document.
internal/ingestion/forkrun/failure_message_test.go:168:sidecar := &ProcessSidecar{
internal/ingestion/forkrun/failure_message_test.go-169-Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/failure_message_test.go-170-Command: visioncanonical.Command{Executable: executable, Args: []string{"-tes...
internal/ingestion/forkrun/failure_message_test.go-171-Env: []string{"FORKRUN_INDEX_HELPER=" + mode}},
internal/ingestion/forkrun/failure_message_test.go-172-Limits: Limits{Index: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient...
internal/ingestion/forkrun/failure_message_test.go-173-State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, ...
internal/ingestion/forkrun/failure_message_test.go-174-CollectionLock: func(string, time.Duration) Lock { return lock },
internal/ingestion/forkrun/failure_message_test.go-175-LockTTL:        time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5...
internal/ingestion/forkrun/failure_message_test.go-176-}
internal/ingestion/forkrun/failure_message_test.go-177-row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
internal/ingestion/forkrun/index_slots_test.go:273:sidecar := &ProcessSidecar{
internal/ingestion/forkrun/index_slots_test.go-274-Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/index_slots_test.go-275-Command: visioncanonical.Command{Executable: executable, Args: []string{"-tes...
internal/ingestion/forkrun/index_slots_test.go-276-Env: []string{"FORKRUN_INDEX_ENSURE_HELPER=1"}},
internal/ingestion/forkrun/index_slots_test.go-277-Limits: Limits{Index: testIndexLimits()}, QdrantURL: server.URL, HTTPClient: ...
internal/ingestion/forkrun/index_slots_test.go-278-State: slotState{get: stateRows(completeState)}, Tasks: noTasks{}, RemoveObj:...
internal/ingestion/forkrun/index_slots_test.go-279-CollectionLock: func(string, time.Duration) Lock { return lock }, IndexSlots:...
internal/ingestion/forkrun/index_slots_test.go-280-LockTTL: time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5 * time...
internal/ingestion/forkrun/index_slots_test.go-281-}
internal/ingestion/forkrun/index_slots_test.go-282-row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
internal/ingestion/forkrun/lookahead_test.go:650:runner.Sidecar = processCanonical{fakeSidecar: sidecar, process: &ProcessSide...
internal/ingestion/forkrun/lookahead_test.go-651-Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/lookahead_test.go-652-Command: visioncanonical.Command{Executable: executable, Args: []string{"-tes...
internal/ingestion/forkrun/lookahead_test.go-653-Env: []string{"FORK_CANONICAL_HELPER=" + mode, "FORK_CANONICAL_HELPER_SEEN=" ...
internal/ingestion/forkrun/lookahead_test.go-654-Limits: Limits{Canonical: testLimits()}}}
internal/ingestion/forkrun/lookahead_test.go-655-ctx, cancel := context.WithCancel(context.Background())
internal/ingestion/forkrun/lookahead_test.go-656-defer cancel()
internal/ingestion/forkrun/lookahead_test.go-657-if mode == "wait" {
internal/ingestion/forkrun/lookahead_test.go-658-go func() { // a stop once the child wrote its working copy
internal/ingestion/forkrun/lookahead_test.go-659-for deadline := time.Now().Add(pipeWait); time.Now().Before(deadline); time.S...
internal/ingestion/forkrun/lookahead_test.go:690:p := &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical...
internal/ingestion/forkrun/lookahead_test.go-691-_, _ = p.Canonical(context.Background(), []byte("{}"), visioncanonical.Expect...
internal/ingestion/forkrun/lookahead_test.go-692-if full := p.Command.Env[:cap(p.Command.Env)]; len(p.Command.Env) != 1 || ful...
internal/ingestion/forkrun/lookahead_test.go-693-t.Fatalf("the shared command's environment was written: %q", full)
internal/ingestion/forkrun/lookahead_test.go-694-}
internal/ingestion/forkrun/lookahead_test.go-695-}
internal/ingestion/forkrun/lookahead_test.go-696-
internal/ingestion/forkrun/lookahead_test.go-697-// hookProgress runs step on every Step.
internal/ingestion/forkrun/lookahead_test.go-698-type hookProgress struct{ step func(name string) }
internal/ingestion/forkrun/lookahead_test.go-699-
internal/ingestion/forkrun/plan_manual_test.go:39:sidecar := &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncan...
internal/ingestion/forkrun/plan_manual_test.go-40-Limits: Limits{Plan: visioncanonical.Limits{MaxRequestBytes: 1 << 26, MaxResu...
internal/ingestion/forkrun/plan_manual_test.go-41-MaxObjectBytes: 1, MaxTotalObjectBytes: 1, MaxChunks: 1, MaxObjects: 1, MaxId...
internal/ingestion/forkrun/plan_manual_test.go-42-MaxNumberBytes: 4300, MaxStderrBytes: 1 << 16, Timeout: 170 * time.Second}}}
internal/ingestion/forkrun/plan_manual_test.go-43-results := map[string]*visioncanonical.PlanResult{}
internal/ingestion/forkrun/plan_manual_test.go-44-for name, parserConfig := range map[string]map[string]any{
internal/ingestion/forkrun/plan_manual_test.go-45-"admitted": {"layout_recognize": "DeepDOC"},
internal/ingestion/forkrun/plan_manual_test.go-46-"toc":      {"layout_recognize": "DeepDOC", "toc_extraction": true},
internal/ingestion/forkrun/plan_manual_test.go-47-} {
internal/ingestion/forkrun/plan_manual_test.go-48-result, err := sidecar.Plan(context.Background(), planRequest(in, scope, src,...
internal/ingestion/forkrun/record_manual_test.go:209:sidecar := &recordingSidecar{inner: &ProcessSidecar{Exclusion: NewChildExclus...
internal/ingestion/forkrun/record_manual_test.go-210-Args: []string{"-B", filepath.Join(dir, "canonical.py")}, Dir: dir, Env: stri...
internal/ingestion/forkrun/record_manual_test.go-211-Limits: ProcessLimits()}}
internal/ingestion/forkrun/record_manual_test.go-212-runner := &Runner{Sidecar: sidecar, Store: &recordingStore{in: in, sidecar: s...
internal/ingestion/forkrun/record_manual_test.go-213-Models: recordModels{}, EmbeddingBatchSize: 16, DocBulkSize: 4, QdrantTextSpa...
internal/ingestion/forkrun/record_manual_test.go-214-Provenance: visioncanonical.Provenance{ForkCommit: head.SourceHead, ManifestS...
internal/ingestion/forkrun/record_manual_test.go-215-if in.Doc.Size != int64(len(source)) {
internal/ingestion/forkrun/record_manual_test.go-216-t.Fatalf("source has %d bytes, the document row %d", len(source), in.Doc.Size)
internal/ingestion/forkrun/record_manual_test.go-217-}
internal/ingestion/forkrun/record_manual_test.go-218-generation := in.Generation
internal/ingestion/forkrun/sidecar_test.go:122:sidecar := &ProcessSidecar{
internal/ingestion/forkrun/sidecar_test.go-123-Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/sidecar_test.go-124-Command: visioncanonical.Command{Executable: executable, Args: []string{"-tes...
internal/ingestion/forkrun/sidecar_test.go-125-Env: []string{indexHelperEnv}},
internal/ingestion/forkrun/sidecar_test.go-126-Limits:     Limits{Index: testIndexLimits()},
internal/ingestion/forkrun/sidecar_test.go-127-QdrantURL:  upstream.URL,
internal/ingestion/forkrun/sidecar_test.go-128-HTTPClient: upstream.Client(),
internal/ingestion/forkrun/sidecar_test.go-129-State:      noState{},
internal/ingestion/forkrun/sidecar_test.go-130-Tasks:      noTasks{},
internal/ingestion/forkrun/sidecar_test.go-131-RemoveObj:  func(context.Context, string, string) error { return nil },
internal/ingestion/forkrun/sidecar_test.go:222:sidecar := &ProcessSidecar{
internal/ingestion/forkrun/sidecar_test.go-223-Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/sidecar_test.go-224-Command: visioncanonical.Command{Executable: executable, Args: []string{"-tes...
internal/ingestion/forkrun/sidecar_test.go-225-Env: []string{"FORKRUN_INDEX_HELPER=refuse"}},
internal/ingestion/forkrun/sidecar_test.go-226-Limits: Limits{Index: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient...
internal/ingestion/forkrun/sidecar_test.go-227-State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, ...
internal/ingestion/forkrun/sidecar_test.go-228-CollectionLock: func(string, time.Duration) Lock { return lock },
internal/ingestion/forkrun/sidecar_test.go-229-LockTTL:        time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5...
internal/ingestion/forkrun/sidecar_test.go-230-}
internal/ingestion/forkrun/sidecar_test.go-231-row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
internal/ingestion/forkrun/sidecar_test.go:254:func earlyCheckSidecar(t *testing.T, qdrantURL string, reg *memLocks) *Proces...
internal/ingestion/forkrun/sidecar_test.go-255-t.Helper()
internal/ingestion/forkrun/sidecar_test.go:256:return &ProcessSidecar{Exclusion: NewChildExclusion(), QdrantURL: qdrantURL, ...
internal/ingestion/forkrun/sidecar_test.go-257-Limits: Limits{Index: testIndexLimits()}, State: noState{}, Tasks: noTasks{},...
internal/ingestion/forkrun/sidecar_test.go-258-VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key,...
  +27 more in internal/ingestion/forkrun/sidecar_test.go
internal/ingestion/forkrun/toc_test.go:469:p := &ProcessSidecar{QdrantURL: "http://qdrant.invalid", HTTPClient: http.Def...
internal/ingestion/forkrun/toc_test.go-470-cache := newMemLLMCache()
internal/ingestion/forkrun/toc_test.go-471-attempt := IndexAttempt{CurrentGeneration: noSettingsChange, Collection: "rag...
internal/ingestion/forkrun/toc_test.go-472-Chunks: []json.RawMessage{json.RawMessage(`{"id":"89ec5e71634ee480"}`)},
internal/ingestion/forkrun/toc_test.go-473-Chat:   &ChatAttempt{Model: forkindex.ChatModel{Name: "chat-model", Mode: "cl...
internal/ingestion/forkrun/toc_test.go-474-gateway, err := p.newGateway(attempt, func() bool { return false })
internal/ingestion/forkrun/toc_test.go-475-if err != nil {
internal/ingestion/forkrun/toc_test.go-476-t.Fatal(err)
internal/ingestion/forkrun/toc_test.go-477-}
internal/ingestion/forkrun/toc_test.go-478-server := httptest.NewServer(gateway)
internal/.../forkrun/vision_replay_manual_test.go:386:process := &forkrun.ProcessSidecar{
internal/.../forkrun/vision_replay_manual_test.go-387-Exclusion: NewChildExclusion(),
internal/.../forkrun/vision_replay_manual_test.go-388-Command:   visioncanonical.Command{Executable: sidecar.Python, Args: []string...
internal/.../forkrun/vision_replay_manual_test.go-389-Limits:    forkrun.ProcessLimits(), QdrantURL: cfg.GetQdrantConfig().Endpoint...
internal/.../forkrun/vision_replay_manual_test.go-390-State: forkindex.SQLStateStore{DB: dao.DB, DAO: dao.NewSystemSettingsDAO()}, ...
internal/.../forkrun/vision_replay_manual_test.go-391-RemoveObj: func(ctx context.Context, bucket, key string) error { return objec...
internal/.../forkrun/vision_replay_manual_test.go-392-CollectionLock: func(key string, wait time.Duration) forkrun.Lock {
internal/.../forkrun/vision_replay_manual_test.go-393-return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
internal/.../forkrun/vision_replay_manual_test.go-394-},
internal/.../forkrun/vision_replay_manual_test.go-395-VisionLock: func(key string, wait time.Duration) forkrun.Lock {
internal/ingestion/forkrun/vision_test.go:610:func leaseSidecar(t *testing.T, reg *memLocks, qdrantURL string, command stri...
internal/ingestion/forkrun/vision_test.go-611-t.Helper()
internal/ingestion/forkrun/vision_test.go:612:return &ProcessSidecar{
internal/ingestion/forkrun/vision_test.go-613-Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/vision_test.go-614-Command:   visioncanonical.Command{Executable: command, Args: []string{"-test...
internal/ingestion/forkrun/vision_test.go-615-Limits:    Limits{Index: testIndexLimits()}, QdrantURL: qdrantURL, HTTPClient...
internal/ingestion/forkrun/vision_test.go-616-State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, ...
internal/ingestion/forkrun/vision_test.go-617-CollectionLock: func(key string, _ time.Duration) Lock { return reg.lock(key,...
internal/ingestion/forkrun/vision_test.go-618-VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key,...
internal/ingestion/forkrun/vision_test.go-619-LockTTL:        150 * time.Millisecond, LockRenewEvery: 50 * time.Millisecond...
internal/ingestion/forkrun/vision_test.go-620-}
internal/ingestion/forkrun/vision_test.go-621-}
internal/ingestion/forkrun/vision_test.go:825:sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client()}
internal/ingestion/forkrun/vision_test.go-826-run := func(rec *settingsRecord, snap map[string]string) error {
internal/ingestion/forkrun/vision_test.go-827-return sidecar.visionSettingsGate(rec.attempt())(context.Background(), snap)
internal/ingestion/forkrun/vision_test.go-828-}
internal/ingestion/forkrun/vision_test.go-829-
internal/ingestion/forkrun/vision_test.go-830-// No collection yet: the snapshot is recorded; a record a failed create
  +34 more in internal/ingestion/forkrun/vision_test.go
+2 more files

mcp: serena/find_referencing_symbols (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
exec
/bin/bash -lc "rtk proxy sed -n '130,340p' internal/ingestion/forkrun/sidecar.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:

// ProcessSidecar runs the sidecar as a local child process per call (operator
// decision 2026-10-04: Python is bundled in the app image). Index calls serve
// a forkindex gateway on a loopback port for the call's duration. Every call
// holds Exclusion shared around its child, before any Kvrocks lease
// (exclusion.go, rebase invariant L26).
type ProcessSidecar struct {
	Command visioncanonical.Command
	Limits  Limits
	// Exclusion is the process's child exclusion, required: without it every
	// call fails before its child.
	Exclusion *ChildExclusion
	// Gateway collaborators.
	QdrantURL  string
	HTTPClient *http.Client
	State      forkindex.StateStore
	Tasks      forkindex.TaskCheckpoint
	RemoveObj  forkindex.ObjectRemover
	// CollectionLock returns the lock on one key of a tenant collection's
	// slotted lock (IndexLockKey), waiting up to wait. An index call holds it
	// for the whole call: shared on a ready collection, exclusive otherwise.
	CollectionLock func(key string, wait time.Duration) Lock
	// VisionLock returns the lock on one key of the lab-wide vision runtime
	// lease (VisionRuntimeLease), waiting up to wait. A range with vision
	// cannot run without it.
	VisionLock func(key string, wait time.Duration) Lock
	// IndexSlots and VisionSlots are fork_sidecar.index_slots and
	// vision_slots: how many index calls of one tenant collection, and how
	// many vision ranges, run at once. Zero is one.
	IndexSlots, VisionSlots int
	LockTTL                 time.Duration
	LockRenewEvery          time.Duration
	// StopTimeout bounds the wait for in-flight gateway mutations.
	StopTimeout time.Duration
}

// ChildExclusion is the process's child exclusion, which Runner.Run holds
// exclusive around a large document.
func (p *ProcessSidecar) ChildExclusion() *ChildExclusion { return p.Exclusion }

func (p *ProcessSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	release, err := p.Exclusion.Shared(ctx, "plan", request.Scope.DocID)
	if err != nil {
		return nil, err
	}
	defer release()
	return visioncanonical.CallPlan(ctx, p.Command, request, p.Limits.Plan)
}

// CanonicalWorkdirEnv carries a canonical call's Docling working directory to
// its child (canonical_bootstrap.CANONICAL_WORKDIR_ENV).
const CanonicalWorkdirEnv = "FORK_CANONICAL_WORKDIR"

// Canonical runs one range's canonical mode. A non-empty workdir reaches the
// child in CanonicalWorkdirEnv on a per-call copy of the command, so
// concurrent calls never share one environment.
func (p *ProcessSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	release, err := p.Exclusion.Shared(ctx, "canonical", expected.Scope.DocID)
	if err != nil {
		return nil, err
	}
	defer release()
	command := p.Command
	if workdir != "" {
		command.Env = append(append(make([]string, 0, len(p.Command.Env)+1), p.Command.Env...), CanonicalWorkdirEnv+"="+workdir)
	}
	return visioncanonical.Call(ctx, command, request, expected, p.Limits.Canonical)
}

// Index runs one range's index mode. The gateway admits exactly the range's
// rows and objects; on any failure it is stopped (in-flight mutations drained)
// and compensated before the error returns. A range with vision takes the
// vision runtime lease before the tenant lock, under one cancel context; the
// child exclusion is held shared before either, and outlives both.
func (p *ProcessSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	vision := attempt.Vision
	if (vision != nil) != (request.VisionModelConfig != nil) {
		return nil, errors.New("index: the request and the attempt disagree on vision")
	}
	if (attempt.Chat != nil) != (request.ChatModelConfig != nil) {
		return nil, errors.New("index: the request and the attempt disagree on the chat model")
	}
	releaseShared, err := p.Exclusion.Shared(ctx, "index", attempt.DocID)
	if err != nil {
		return nil, err
	}
	defer releaseShared()
	runCtx := ctx
	if vision != nil {
		if p.VisionLock == nil {
			return nil, errors.New("index: no vision runtime lease is configured")
		}
		visionLease := SlotLock{Key: VisionRuntimeLease, Locks: p.VisionLock, Wait: VisionWait, TTL: p.LockTTL, RenewEvery: p.LockRenewEvery}
		leased, releaseVision, err := visionLease.Shared(ctx, max(p.VisionSlots, 1))
		if errors.Is(err, ErrLeaseUnavailable) {
			return nil, ErrVisionRuntimeBusy
		}
		if err != nil {
			return nil, fmt.Errorf("vision runtime lease: %w", err)
		}
		defer releaseVision()
		runCtx = leased
		// Under the lease (a waiting range touches nothing) and before the
		// tenant lock, any write or any render. A run whose settings changed
		// after it read them fails as such, not as the mismatch its stale
		// settings would meet; the fence is checked again under the tenant
		// lock.
		if err := checkSettingsGeneration(runCtx, attempt); err != nil {
			return nil, leaseError(runCtx, err)
		}
		if err := p.earlySettingsCheck(runCtx, vision); err != nil {
			// A change committed after the check above shows as a mismatch:
			// read the generation again and report it as the settings change
			// it is (review_f_f_fix N5).
			var mismatch *VisionSettingsMismatch
			if errors.As(err, &mismatch) {
				if fence := checkSettingsGeneration(runCtx, attempt); errors.Is(fence, ErrSettingsChanged) {
					return nil, fence
				}
			}
			return nil, err
		}
	}
	held, release, shared, err := p.holdTenant(runCtx, attempt)
	if err != nil {
		return nil, fmt.Errorf("collection lock: %w", err)
	}
	defer release()
	// The settings fence: under the tenant lock a settings change cannot
	// commit, so a generation equal to the run's holds for the whole call.
	if err := checkSettingsGeneration(held, attempt); err != nil {
		return nil, leaseError(held, err)
	}

	gateway, err := p.newGateway(attempt, func() bool { return held.Err() != nil })
	if err != nil {
		return nil, err
	}
	gateway.Shared = shared
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, err
	}
	server := &http.Server{Handler: gateway, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 2 * time.Minute}
	served := make(chan struct{})
	go func() {
		defer close(served)
		_ = server.Serve(listener)
	}()
	request.GatewayURL = "http://" + listener.Addr().String()

	result, callErr := visioncanonical.CallIndex(held, p.Command, request, p.Limits.Index)
	stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), p.StopTimeout)
	defer cancel()
	stopErr := gateway.Stop(stopCtx)
	if server.Shutdown(stopCtx) != nil {
		_ = server.Close()
	}
	<-served
	// A lost lease cancels the call; report it as such, never as a user stop
	// (upstream maps context.Canceled to STOPPED).
	callErr = leaseError(held, callErr)
	if callErr == nil && stopErr == nil {
		callErr = checkTOCResult(gateway.AdmittedTOCID(), result)
	}
	if refused := gateway.SharedRefusal(); callErr == nil && refused != nil {
		// The fork downgrades a refused ensure step to a warning and goes on;
		// a range that needed a schema step under a shared hold fails anyway.
		callErr = refused
	}
	cacheRefusals := gateway.CacheRefusals()
	if len(cacheRefusals) > 0 {
		common.Warn("fork index gateway counted LLM cache failures", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.Any("refusals", cacheRefusals))
	}
	if refusal := gateway.Refusal(); refusal != nil {
		common.Warn("fork index gateway refused a sidecar request", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.Error(refusal))
		if callErr != nil && !LeaseLost(held, callErr) {
			// The sidecar reduces its failure to a code. The refusal is context,
			// not a proven cause: the gateway tolerates some refusals the fork
			// swallows, so the sidecar's failure leads. Both stay reachable
			// through errors.As.
			callErr = fmt.Errorf("%w (after gateway refusal: %w)", callErr, refusal)
		}
	}
	if backend := gateway.BackendFailure(); backend != "" {
		common.Warn("fork index gateway check failed on a backend", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.String("failure", backend))
		if callErr != nil && !LeaseLost(held, callErr) {
			// Text only (%s): a backend failure must never carry a context
			// error that the ingestor would read as a user stop.
			callErr = fmt.Errorf("%w (after gateway backend failure: %s)", callErr, backend)
		}
	}
	if callErr == nil && stopErr == nil {
		result.CacheRefusals = cacheRefusals
		return result, nil
	}
	if stopErr != nil {
		// In-flight mutations did not finish: compensation could miss a write,
		// so it is not attempted; the document purge owns the cleanup.
		return nil, errors.Join(callErr, fmt.Errorf("stop gateway: %w", stopErr))
	}
	if LeaseLost(held, callErr) {
		// The run, vision or collection lease may belong to another holder now,
		// whose writes to the same point ids compensation would delete. The ledger
		// written before the first range makes the next owner's pre-run purge
		// (or the sweep) remove this attempt's points instead.
		return nil, callErr
	}

exec
/bin/bash -lc "rtk proxy sed -n '250,450p' internal/ingestion/forkrun/runner.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
}

// Run parses, embeds and indexes the document with the fork's code. A prior
// run's output is purged only once this run's plan admitted the document and
// its models resolved (rebase invariant L32). A document above largeSource is
// read and run under the large-source gate, waiting up to LargeSourceWait,
// and under the process's child exclusion, taken after the gate and released
// before it: no other sidecar child of this process overlaps its source read
// or its own children (operator decision 2026-11-11).
func (r *Runner) Run(ctx context.Context, in Input, progress Progress) (*Output, error) {
	if in.Task == nil || in.Task.PipelineLogID == nil || *in.Task.PipelineLogID == "" {
		return nil, errors.New("fork profile: task has no run identity")
	}
	doc, kb := in.Doc, in.KB
	if err := refuseCustomPipeline(doc); err != nil {
		return nil, err
	}
	profile, err := r.Store.Profile(ctx, kb.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: %w", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return nil, errors.New("fork profile: dataset has no fork profile")
	}
	if in.Defaults, err = r.Store.TenantDefaults(ctx, in.Tenant.ID); err != nil {
		return nil, fmt.Errorf("fork profile: tenant default models: %w", err)
	}
	gated, release, err := holdLargeSource(ctx, doc, r.LargeSourceLock, LargeSourceWait, r.LockTTL, r.LockRenewEvery)
	if err != nil {
		return nil, err
	}
	defer release()
	if doc.Size > largeSource {
		owner, ok := r.Sidecar.(interface{ ChildExclusion() *ChildExclusion })
		if !ok {
			return nil, errNoChildExclusion
		}
		held, releaseExclusive, err := owner.ChildExclusion().Exclusive(gated, doc.ID)
		if err != nil {
			return nil, leaseError(gated, err)
		}
		defer releaseExclusive()
		gated = held
	}
	// The gate's context is a child of ctx: a lost gate ends a call with a
	// bare context.Canceled, which must not read as a user stop.
	out, err := r.run(gated, in, profile, progress)
	return out, leaseError(gated, err)
}

// run is Run after the gate: it reads the source and runs the document.
func (r *Runner) run(ctx context.Context, in Input, profile *entity.ForkDatasetProfile, progress Progress) (*Output, error) {
	doc, kb := in.Doc, in.KB
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: kb.ID, DocID: doc.ID, Generation: *in.Task.PipelineLogID}

	source, err := r.Store.SourceBytes(ctx, doc)
	if err != nil {
		return nil, fmt.Errorf("fork profile: read source: %w", err)
	}
	// The fork's task and digest carry the document row's size; it must be
	// the stored source's size.
	if doc.Size != int64(len(source)) {
		return nil, fmt.Errorf("fork profile: document size %d differs from the stored source (%d bytes)", doc.Size, len(source))
	}
	sum := sha256.Sum256(source)
	src := visioncanonical.Source{Name: docName(doc), SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(source)}
	docConfig, err := r.Store.DocumentConfig(ctx, doc.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: document config: %w", err)
	}
	parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)

	plan, err := r.Sidecar.Plan(ctx, planRequest(in, scope, src, parserConfig, kbParserConfig))
	if err != nil {
		return nil, fmt.Errorf("fork profile: plan: %w", err)
	}
	if len(plan.Refused) > 0 {
		return nil, fmt.Errorf("%w: %s", ErrNotAdmitted, strings.Join(plan.Refused, ", "))
	}
	// The run-only checks (this process's environment and the plan's ranges) and
	// the model checks the request shares (admitModels) come before anything is
	// purged or written. A plan with no range resolves no model, as the fork
	// fails such a document before any model is used.
	var models admittedModels
	if len(plan.Ranges) > 0 {
		if err := r.runOnlyChecks(plan, doc.Type); err != nil {
			return nil, err
		}
		if models, err = admitModels(ctx, r.Models, r.ChatMode, r.ChatStubURL, scope.TenantID, kb, in.Defaults.LLMID,
			modelNeeds{vision: plan.Vision, settings: plan.VisionSettings, toc: plan.TOC}); err != nil {
			return nil, err
		}
	}

	// A prior fork run of this document (a rerun, a redelivery) leaves points,
	// objects, metadata and ledger rows; this run starts from nothing, as the
	// fork's rerun does, once its own plan admitted the document. A purge that
	// failed after it opened (a purge-open row) is finished here too, so the
	// row goes with this run's purge (VG design §8 row 4).
	prior, err := r.Store.Ledger(ctx, doc.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: read ledger: %w", err)
	}
	purgeOpen := false
	if len(prior) == 0 {
		if purgeOpen, err = r.Store.PurgeOpen(ctx, doc.ID); err != nil {
			return nil, fmt.Errorf("fork profile: read purge-open row: %w", err)
		}
	}
	if len(prior) > 0 || purgeOpen {
		if err := r.Purger.PurgeDocument(ctx, scope.TenantID, scope.KBID, scope.DocID); err != nil {
			return nil, fmt.Errorf("fork profile: purge prior run: %w", err)
		}
	}
	if len(plan.Ranges) == 0 {
		// The fork's queue_tasks resets the document's counts to zero and fails the
		// document with this message when it queues no task (0 pages, an unreadable
		// PDF, an empty range, an empty table), writing no task row and seeding no
		// counter. Go ends the run the same way: no ledger, and the failed task
		// carries this text as its terminal message. The fork deletes the prior
		// output first, so a prior run is purged above. The document's counts are
		// already zero, with the knowledge base moved by the same delta: the run
		// start took them out (L16, resetDocumentForRun).
		return nil, ErrNothingToParse
	}

	ledger := make([]*entity.Task, len(plan.Ranges))
	for i, rng := range plan.Ranges {
		digest := rng.Digest
		ledger[i] = &entity.Task{ID: ledgerID(in.Task.ID, scope.Generation, i, rng), DocID: doc.ID,
			FromPage: rng.FromPage, ToPage: rng.ToPage, Digest: &digest}
	}
	if err := r.Store.CreateLedger(ctx, ledger); err != nil {
		return nil, fmt.Errorf("fork profile: write ledger: %w", err)
	}
	vision, chat, modelConfig := models.vision, models.chat, models.embedding
	if progress != nil {
		progress.Total(ctx, 2*len(plan.Ranges))
	}

	out := &Output{Enrichment: plan.Enrichment, SettingsGeneration: profile.SettingsGeneration}
	canonical := func(ctx context.Context, i int) (*visioncanonical.Result, map[string]any, error) {
		task := forkTask(in, scope, src, ledger[i].ID, plan.Ranges[i], parserConfig, kbParserConfig, len(source))
		return r.canonicalRange(ctx, scope, src, task, ledger[i].ID)
	}
	// Canonical calls may run ahead (lookahead.go); the index stays in range
	// order under ctx, and so do the Steps, the ledger, the counts and the fold.
	// The run counts in the child budget until every look-ahead child is
	// reaped: its leave is deferred before ahead.stop, so it runs after it.
	leave := r.Children.enter()
	defer leave()
	ahead := r.lookahead(ctx, doc, plan.Ranges, canonical)
	defer ahead.stop()
	fail := func(err error) error {
		if ahead == nil {
			return err
		}
		return ahead.fail(err)
	}
	for i, rng := range plan.Ranges {
		task := forkTask(in, scope, src, ledger[i].ID, rng, parserConfig, kbParserConfig, len(source))
		var chunks *visioncanonical.Result
		var metadata map[string]any
		if ahead == nil {
			if chunks, metadata, err = canonical(ctx, i); err != nil {
				return nil, rangeError(rng, err)
			}
		} else if chunks, metadata, err = ahead.take(i); err != nil {
			return nil, err
		}
		if progress != nil {
			progress.Step(ctx, fmt.Sprintf("canonical %d-%d", rng.FromPage, rng.ToPage), fmt.Sprintf("Page(%d~%d): %d chunks", rng.FromPage+1, rng.ToPage, len(chunks.Chunks)))
		}
		if ahead != nil {
			// An origin recorded since take admits no further index.
			if err := ahead.admit(); err != nil {
				return nil, err
			}
		}
		indexed, err := r.indexRange(ctx, in, scope, src, task, ledger[i].ID, rng, chunks, modelConfig, vision, chat, profile.SettingsGeneration)
		if err != nil {
			return nil, fail(rangeError(rng, err))
		}
		if err := r.Store.CompleteRange(ctx, ledger[i].ID); err != nil {
			return nil, fail(fmt.Errorf("fork profile: complete range: %w", err))
		}
		// Logged whether or not progress is reported.
		skips := regionSkipReport(in, ledger[i].ID, indexed)
		if progress != nil {
			progress.Step(ctx, fmt.Sprintf("index %d-%d", rng.FromPage, rng.ToPage),
				fmt.Sprintf("Page(%d~%d): indexed %d chunks%s%s%s", rng.FromPage+1, rng.ToPage, indexed.ChunkCount, tocReport(indexed),
					cacheReport(in, ledger[i].ID, indexed), skips))
		}
		out.ChunkCount += int(indexed.Accounting.ChunkCount)
		out.TokenCount += int(indexed.Accounting.TokenCount)
		if indexed.TOC != nil {
			// The fork counts a TOC chunk it inserted as one chunk and no tokens
			// (insert_toc_chunk); the result passed the gateway's TOC id check.
			out.ChunkCount += int(indexed.TOC.ChunkNum)
			out.TokenCount += int(indexed.TOC.TokenNum)
		}

exec
/bin/bash -lc "rtk proxy sed -n '54,145p' internal/ingestion/service/fork_document.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func newForkRunner() (*forkrun.Runner, error) {
	cfg := server.GetConfig()
	if cfg == nil || !cfg.GetForkSidecarConfig().Enabled() {
		return nil, errors.New("fork profile: fork_sidecar is not configured")
	}
	sidecar := cfg.GetForkSidecarConfig()
	if sidecar.ChatModel != config.ForkChatModelStub && sidecar.ChatModel != config.ForkChatModelCloud {
		return nil, fmt.Errorf("fork profile: fork_sidecar.chat_model %q is neither stub nor cloud", sidecar.ChatModel)
	}
	if sidecar.IndexSlots > forkrun.MaxSlots || sidecar.VisionSlots > forkrun.MaxSlots || sidecar.CanonicalLookaheadSlots > forkrun.MaxSlots {
		return nil, fmt.Errorf("fork profile: fork_sidecar.index_slots %d, vision_slots %d and canonical_lookahead_slots %d must not exceed %d",
			sidecar.IndexSlots, sidecar.VisionSlots, sidecar.CanonicalLookaheadSlots, forkrun.MaxSlots)
	}
	manifest, err := os.ReadFile(filepath.Join(sidecar.Dir, "manifest.json"))
	if err != nil {
		return nil, fmt.Errorf("fork profile: read sidecar manifest: %w", err)
	}
	var head struct {
		SourceHead string `json:"source_head"`
	}
	if err := json.Unmarshal(manifest, &head); err != nil || head.SourceHead == "" {
		return nil, errors.New("fork profile: sidecar manifest has no source_head")
	}
	sum := sha256.Sum256(manifest)
	// max_tokens falls back to the catalog the vendored fork loads, not to the Go
	// server's provider catalog.
	catalog, err := forkrun.LoadFactoryCatalog(sidecar.Dir, manifest)
	if err != nil {
		return nil, err
	}
	objects := storage.GetStorageFactory().GetStorage()
	docEngine := engine.Get()
	if objects == nil || docEngine == nil {
		return nil, errors.New("fork profile: object storage and the document engine are required")
	}
	qdrant := cfg.GetQdrantConfig()
	documents := documentpkg.NewDocumentService()
	process := &forkrun.ProcessSidecar{
		Command: visioncanonical.Command{Executable: sidecar.Python, Args: []string{"-B", filepath.Join(sidecar.Dir, "canonical.py")},
			Env: sidecar.Env, Dir: sidecar.Dir},
		Limits:     forkrun.ProcessLimits(),
		Exclusion:  forkrun.NewChildExclusion(),
		QdrantURL:  qdrant.Endpoint(),
		HTTPClient: &http.Client{Timeout: 120 * time.Second},
		State:      forkindex.SQLStateStore{DB: dao.DB, DAO: dao.NewSystemSettingsDAO()},
		Tasks:      forkindex.SQLTaskCheckpoint{DB: dao.DB, DAO: dao.NewTaskDAO()},
		RemoveObj: func(ctx context.Context, bucket, key string) error {
			return objects.Remove(ctx, bucket, key)
		},
		// One key of the tenant lock or the vision lease each; the slotted lock
		// bounds the wait (rebase invariant L26).
		CollectionLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		VisionLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		IndexSlots: sidecar.IndexSlots, VisionSlots: sidecar.VisionSlots,
		LockTTL: 5 * time.Minute, LockRenewEvery: time.Minute, StopTimeout: 150 * time.Second,
	}
	return &forkrun.Runner{
		Sidecar:            process,
		Enricher:           process,
		Enrichment:         forkrun.EnrichmentRows{DB: dao.DB},
		VLMCallCap:         sidecar.EnrichmentVLMCallCap,
		Store:              forkrun.SQLStore{DB: dao.DB, Objects: objects, SourceAddress: documents.GetDocumentStorageAddress},
		Purger:             forkrun.EnginePurger{DB: dao.DB, Engine: docEngine, Objects: objects},
		Models:             NewForkModels(catalog),
		ChatMode:           sidecar.ChatModel,
		ChatStubURL:        sidecar.ChatStubURL,
		LLMCache:           kvrocksLLMCache{},
		Provenance:         visioncanonical.Provenance{ForkCommit: head.SourceHead, ManifestSHA256: hex.EncodeToString(sum[:])},
		EmbeddingBatchSize: 16,
		DocBulkSize:        4,
		QdrantTextSparse:   forkworker.QdrantSettings(sidecar.QdrantTextSparse),
		// The large-source gate, a single lock on one key, as the vision lease
		// (rebase invariant L26).
		LargeSourceLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		LockTTL: 5 * time.Minute, LockRenewEvery: time.Minute,
		// One key of the look-ahead slotted lock, tried once (rebase invariant L26).
		CanonicalParallel: sidecar.CanonicalParallel, LookaheadSlots: sidecar.CanonicalLookaheadSlots,
		LookaheadLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		// The process's child budget, over every fork run of this ingestor.
		Children: forkrun.NewChildBudget(sidecar.CanonicalLookaheadChildren),
	}, nil
}

// NewForkModels returns the fork's model resolution over the vendored fork's

codex
The five spawn entries take shared before their inner leases and defer its release first. `Run` takes exclusive between gate acquisition and the source read. I’m now checking interface dispatch, constructor coverage, and whether the pins exercise those paths.
mcp: serena/find_referencing_symbols started
mcp: serena/find_referencing_symbols (completed)
mcp: serena/find_referencing_symbols started
mcp: serena/find_referencing_symbols (completed)
exec
/bin/bash -lc "rtk proxy sed -n '1,35p' internal/ingestion/forkrun/vision_replay_manual_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
//go:build manual

package forkrun_test

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/server"
	servicepkg "ragflow/internal/service"
	documentpkg "ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// recording is the oracle's export/recording.json (vision_sidecar/harness/oracle_export.py): what the

exec
/bin/bash -lc "rtk proxy sed -n '237,342p' internal/ingestion/forkrun/enrich.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func (p *ProcessSidecar) Enrich(ctx context.Context, request visioncanonical.EnrichRequest, attempt EnrichAttempt) (*EnrichCall, error) {
	if (attempt.VLM != nil) != (request.VLMModelConfig != nil) {
		return nil, errors.New("enrich: the request and the attempt disagree on the VLM model")
	}
	releaseShared, err := p.Exclusion.Shared(ctx, "enrich", attempt.DocID)
	if err != nil {
		return nil, err
	}
	defer releaseShared()
	client, err := qdrant.NewClient(p.QdrantURL, p.HTTPClient)
	if err != nil {
		return nil, err
	}
	enrichment := forkindex.EnrichmentAttempt{Generation: attempt.Generation, ExpectedVersion: attempt.ExpectedVersion,
		VLM: attempt.VLM, DryRun: request.VLMDryRun}
	scope := qdrant.Scope{DatasetID: attempt.KBID, DocID: attempt.DocID}
	if enrichment.TextChunkIDs, err = documentPointIDs(ctx, client, attempt.Collection, scope, true); err != nil {
		return nil, fmt.Errorf("enrich: text points: %w", err)
	}
	gatewayAttempt := forkindex.Attempt{Collection: attempt.Collection, KBID: attempt.KBID, DocID: attempt.DocID,
		TaskID: attempt.TaskID, DocEnabled: true, ObjectKeys: attempt.ObjectKeys, Enrichment: &enrichment}
	var vision *VisionAttempt
	exists, err := client.CollectionExists(ctx, attempt.VisionCollection)
	if err != nil {
		return nil, fmt.Errorf("enrich: vision collection check: %w", err)
	}
	if exists {
		// The fork's GC deletes stale groups from an existing vision collection
		// whether or not the document is vision-on: the attempt admits it with
		// the dataset's recorded settings (S2 hand-off F4).
		recorded, err := attempt.Recorded(ctx)
		if err != nil {
			return nil, fmt.Errorf("enrich: recorded vision settings: %w", err)
		}
		if len(recorded) == 0 {
			return nil, ErrVisionSettingsUnrecorded
		}
		if enrichment.VisionPointIDs, err = documentPointIDs(ctx, client, attempt.VisionCollection, scope, false); err != nil {
			return nil, fmt.Errorf("enrich: vision points: %w", err)
		}
		gatewayAttempt.VisionCollection, gatewayAttempt.VisionSettings = attempt.VisionCollection, recorded
		vision = &VisionAttempt{Collection: attempt.VisionCollection, Settings: recorded, Recorded: attempt.Recorded, Record: attempt.Record}
	}

	held, release, err := p.tenantLock(attempt.Collection).Exclusive(ctx)
	if err != nil {
		return nil, fmt.Errorf("collection lock: %w", err)
	}
	defer release()
	if err := checkSettingsGeneration(held, IndexAttempt{SettingsGeneration: attempt.SettingsGeneration,
		CurrentGeneration: attempt.CurrentGeneration}); err != nil {
		return nil, leaseError(held, err)
	}
	gateway, err := forkindex.New(gatewayAttempt, p.QdrantURL, p.HTTPClient, p.State, enrichmentCheckpoint{}, p.RemoveObj,
		func() bool { return held.Err() != nil })
	if err != nil {
		return nil, err
	}
	gateway.Document, gateway.WriteVersion, gateway.Decisions = attempt.Document, attempt.WriteVersion, attempt.Decisions
	gateway.LeaseAlive = func() bool { return ctx.Err() == nil }
	gateway.ObjectExists, gateway.PutObject, gateway.GetObject = attempt.ObjectExists, attempt.PutObject, attempt.GetObject
	if vision != nil {
		gateway.VisionSettings = p.visionSettingsGate(vision)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, err
	}
	server := &http.Server{Handler: gateway, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 2 * time.Minute}
	served := make(chan struct{})
	go func() {
		defer close(served)
		_ = server.Serve(listener)
	}()
	request.GatewayURL = "http://" + listener.Addr().String()

	result, callErr := visioncanonical.CallEnrich(held, p.Command, request, p.Limits.Enrich)
	stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), p.StopTimeout)
	defer cancel()
	stopErr := gateway.Stop(stopCtx)
	if server.Shutdown(stopCtx) != nil {
		_ = server.Close()
	}
	<-served
	call := &EnrichCall{Result: result, Err: leaseError(held, callErr), Refusal: gateway.Refusal(), Backend: gateway.BackendFailure(),
		Stamp: gateway.Stamp()}
	if stopErr != nil {
		call.Err = errors.Join(call.Err, fmt.Errorf("stop gateway: %w", stopErr))
	}
	if call.Refusal != nil {
		common.Warn("fork enrichment gateway refused a sidecar request", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.Error(call.Refusal))
	}
	if call.Backend != "" {
		common.Warn("fork enrichment gateway check failed on a backend", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.String("failure", call.Backend))
	}
	return call, nil
}

// documentPointIDs reads the external ids (payload id) of every point of the
// document in the collection; for the text collection without the document's
// group points and compiled products (the fork loader's must_not on
// artifact_group_kind and compile_kwd, artifact_enrichment.py:165), which the
// gateway would otherwise treat as members.
func documentPointIDs(ctx context.Context, client *qdrant.Client, collection string, scope qdrant.Scope, text bool) ([]string, error) {

exec
/bin/bash -lc "rtk proxy sed -n '163,300p' internal/ingestion/forkrun/visualgraph.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func (p *ProcessSidecar) VisualGraph(ctx context.Context, in VisualGraphInput) (VisualGraphRun, error) {
	run := VisualGraphRun{Outcome: VisualGraphFailed}
	wiper, ok := in.Engine.(visualGraphWiper)
	if !ok {
		return run, errors.New("visual graph: the engine has no visual-graph wipe")
	}
	if in.DB == nil || in.CurrentGeneration == nil || p.CollectionLock == nil {
		return run, errors.New("visual graph: no database, settings fence or collection lock is configured")
	}
	releaseShared, err := p.Exclusion.Shared(ctx, "visual_graph", in.KBID)
	switch {
	case errors.Is(err, errNoChildExclusion):
		return run, err
	case LeaseLost(ctx, err):
		run.Outcome = VisualGraphLeaseLost
		return run, errors.Join(errLeaseLost, err)
	case err != nil:
		run.Outcome = VisualGraphShutdown
		return run, fmt.Errorf("visual graph build stopped: %w", err)
	}
	defer releaseShared()
	collection := TenantCollection(in.TenantID)
	lease := &vgLease{build: ctx, lock: p.tenantLock(collection), fence: func(held context.Context) error {
		return checkSettingsGeneration(held, IndexAttempt{SettingsGeneration: in.SettingsGeneration,
			CurrentGeneration: in.CurrentGeneration})
	}}
	defer lease.releaseHold()
	fence := &vgFence{db: in.DB, kb: in.KBID, token: in.Token, owner: "vg-" + in.BuildID, alive: lease.alive}
	attempt := forkindex.Attempt{Collection: collection, KBID: in.KBID, TaskID: in.BuildID,
		VisualGraph: &forkindex.VisualGraphAttempt{KB: in.KBID, Token: in.Token, Documents: in.Documents,
			Fence: fence.run, Acquire: lease.acquire,
			Extend:  func(context.Context) bool { return lease.alive() },
			Owned:   func(context.Context) bool { return lease.alive() },
			Release: func(context.Context) error { lease.releaseHold(); return nil }}}
	gateway, err := forkindex.New(attempt, p.QdrantURL, p.HTTPClient, p.State, visualGraphCheckpoint{}, p.RemoveObj,
		func() bool { return !lease.alive() })
	if err != nil {
		return run, err
	}
	request := visioncanonical.VisualGraphRequest{Schema: visioncanonical.VisualGraphSchema, RequestID: "vg-" + in.BuildID,
		Scope: visioncanonical.VisualGraphScope{TenantID: in.TenantID, KBID: in.KBID}, Profile: visioncanonical.Profile,
		Task: visioncanonical.VisualGraphTask{ID: in.BuildID, TenantID: in.TenantID, KBID: in.KBID,
			TaskType: visioncanonical.VisualGraphTaskType, Language: in.Language, KBParserConfig: in.KBParserConfig},
		Collection: collection, ModelConfig: in.ModelConfig, VisionModelConfig: in.VisionModelConfig, Settings: in.Settings}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return run, err
	}
	server := visualGraphServer(gateway)
	served := make(chan struct{})
	go func() {
		defer close(served)
		_ = server.Serve(listener)
	}()
	request.GatewayURL = "http://" + listener.Addr().String()

	result, callErr := visioncanonical.CallVisualGraph(ctx, p.Command, request, p.Limits.VisualGraph)
	stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), p.StopTimeout)
	defer cancel()
	stopErr := gateway.Stop(stopCtx)
	if server.Shutdown(stopCtx) != nil {
		_ = server.Close()
	}
	<-served
	run.Result, run.Refusal, run.Backend = result, gateway.Refusal(), gateway.BackendFailure()
	run.Mutated, run.LeaseRefusal = gateway.Mutated(), lease.refusal()
	if run.Refusal != nil {
		common.Warn("fork visual-graph gateway refused a sidecar request", zap.String("task_id", in.BuildID),
			zap.String("kb_id", in.KBID), zap.Error(run.Refusal))
	}
	if run.Backend != "" {
		common.Warn("fork visual-graph gateway check failed on a backend", zap.String("task_id", in.BuildID),
			zap.String("kb_id", in.KBID), zap.String("failure", run.Backend))
	}

	var runErr error
	switch {
	case LeaseLost(ctx, callErr) || lease.lost() || (result != nil && result.LeaseLost):
		run.Outcome, runErr = VisualGraphLeaseLost, errors.Join(errLeaseLost, callErr)
	case ctx.Err() != nil:
		run.Outcome, runErr = VisualGraphShutdown, fmt.Errorf("visual graph build stopped: %w", context.Cause(ctx))
	case gateway.Superseded():
		run.Outcome, runErr = VisualGraphSuperseded, forkindex.ErrVisualGraphSuperseded
		if errors.Is(run.Refusal, forkindex.ErrVisualGraphSuperseded) {
			runErr = run.Refusal
		}
	case run.LeaseRefusal == forkindex.VisualGraphLeaseSettings:
		// The settings generation moved since the build read it: its inputs
		// changed, so it is no retry; the dataset stays due.
		run.Outcome, runErr = VisualGraphSuperseded, errors.Join(forkindex.ErrVisualGraphSuperseded, ErrSettingsChanged)
	case run.LeaseRefusal == forkindex.VisualGraphLeaseContended:
		run.Outcome, runErr = VisualGraphContended, errVisualGraphContended
	case callErr == nil && stopErr == nil && result.Status == visioncanonical.VisualGraphOK && run.Refusal == nil &&
		run.Backend == "":
		run.Outcome = VisualGraphSuccess
	default:
		runErr = visualGraphFailure(run, callErr, stopErr)
	}
	switch run.Outcome {
	case VisualGraphSuperseded, VisualGraphContended, VisualGraphFailed:
		if !run.Mutated {
			break
		}
		// Never a partial graph (r1 M7). The wipe runs on the build lease's
		// context: a lease lost meanwhile stops it, since another holder may
		// be writing.
		if wipeErr := wiper.WipeVisualGraph(ctx, collection, in.KBID); wipeErr != nil {
			switch {
			case LeaseLost(ctx, wipeErr):
				run.Outcome, runErr = VisualGraphLeaseLost, errors.Join(errLeaseLost, wipeErr)
			case ctx.Err() != nil:
				run.Outcome, runErr = VisualGraphShutdown, fmt.Errorf("visual graph wipe stopped: %w", context.Cause(ctx))
			default:
				run.Outcome, runErr = VisualGraphFailed, errors.Join(runErr, fmt.Errorf("visual graph wipe: %w", wipeErr))
			}
			break
		}
		run.Wiped = true
	}
	return run, runErr
}

// visualGraphServer serves one build's gateway. It sets no whole-request
// ReadTimeout: net/http keeps that read deadline while a handler runs and
// cancels the request's context when it passes, and acquire() legitimately
// waits up to IndexBudget for the collection lock within its request. The
// header read stays bounded; the child's Qdrant client bounds its own calls.
func visualGraphServer(handler http.Handler) *http.Server {
	return &http.Server{Handler: handler, ReadHeaderTimeout: 10 * time.Second}
}

// visualGraphFailure is the error of a failed build: the call's error or the
// fork's own message, the gateway's refusal and backend failure, and a gateway
// that did not stop.
func visualGraphFailure(run VisualGraphRun, callErr, stopErr error) error {
	var errs []error
	switch {
	case callErr != nil:

exec
/bin/bash -lc "rtk proxy sed -n '1,305p' internal/ingestion/forkrun/exclusion_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
package forkrun

import (
	"context"
	"errors"
	"reflect"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"
)

// Pins of the child exclusion alone (p5_u2_exclusive_large_design.md E1):
// shared holders overlap, an exclusive waits for them and blocks new shared
// takes, a cancelled pending exclusive clears that, the owner's token passes,
// and a wait ends with the caller's context.

// exclusionWait bounds every wait of these pins; a wait that runs out fails
// the test instead of hanging on a lock that ignores its context.
const exclusionWait = 5 * time.Second

// settle is how long a take that must not proceed is watched.
const settle = 100 * time.Millisecond

// state reports the lock's state: shared holders, whether an exclusive is
// held, pending exclusives.
func (e *ChildExclusion) state() (shared int, exclusive bool, pending int) {
	e.mu.Lock()
	defer e.mu.Unlock()
	return len(e.holders), e.owner != nil, len(e.pending)
}

// sharedTake runs Shared in a goroutine; done carries its outcome.
type sharedTake struct {
	done    chan struct{}
	release func()
	err     error
}

func takeShared(e *ChildExclusion, ctx context.Context, kind, docID string) *sharedTake {
	t := &sharedTake{done: make(chan struct{})}
	go func() {
		defer close(t.done)
		t.release, t.err = e.Shared(ctx, kind, docID)
	}()
	return t
}

type exclusiveTake struct {
	done    chan struct{}
	ctx     context.Context
	release func()
	err     error
}

func takeExclusive(e *ChildExclusion, ctx context.Context, docID string) *exclusiveTake {
	t := &exclusiveTake{done: make(chan struct{})}
	go func() {
		defer close(t.done)
		t.ctx, t.release, t.err = e.Exclusive(ctx, docID)
	}()
	return t
}

// returned reports whether done closed within exclusionWait.
func returned(done <-chan struct{}) bool {
	select {
	case <-done:
		return true
	case <-time.After(exclusionWait):
		return false
	}
}

// stillWaiting reports whether done is still open after settle.
func stillWaiting(done <-chan struct{}) bool {
	select {
	case <-done:
		return false
	case <-time.After(settle):
		return true
	}
}

func logLines(logs *observer.ObservedLogs, msg string) []observer.LoggedEntry {
	return logs.FilterMessage(msg).All()
}

// E1 shared/shared: two shared holders overlap.
func TestChildExclusionSharedHoldersOverlap(t *testing.T) {
	e := NewChildExclusion()
	a := takeShared(e, context.Background(), "plan", "doc-a")
	b := takeShared(e, context.Background(), "canonical", "doc-b")
	if !returned(a.done) || !returned(b.done) || a.err != nil || b.err != nil {
		t.Fatalf("shared takes: %v, %v; want both held at once", a.err, b.err)
	}
	if shared, exclusive, pending := e.state(); shared != 2 || exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d; want 2, false, 0", shared, exclusive, pending)
	}
	a.release()
	b.release()
	b.release() // idempotent
	if shared, _, _ := e.state(); shared != 0 {
		t.Fatalf("holders %d after release; want 0", shared)
	}
}

// E1 exclusive waits for holders: taken only after every shared holder
// released; the drain count is logged.
func TestChildExclusionExclusiveWaitsForEveryHolder(t *testing.T) {
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	e := NewChildExclusion()
	releaseA, errA := e.Shared(context.Background(), "plan", "doc-a")
	releaseB, errB := e.Shared(context.Background(), "index", "doc-b")
	if errA != nil || errB != nil {
		t.Fatalf("shared takes: %v, %v", errA, errB)
	}
	x := takeExclusive(e, context.Background(), "large")
	if !stillWaiting(x.done) {
		t.Fatal("exclusive taken beside two shared holders")
	}
	releaseA()
	if !stillWaiting(x.done) {
		t.Fatal("exclusive taken beside one shared holder")
	}
	releaseB()
	if !returned(x.done) || x.err != nil {
		t.Fatalf("exclusive: %v; want taken after the last holder released", x.err)
	}
	if shared, exclusive, pending := e.state(); shared != 0 || !exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d; want 0, true, 0", shared, exclusive, pending)
	}
	drain := logLines(logs, "fork profile: large run waits for children to return")
	if len(drain) != 1 {
		t.Fatalf("drain lines %d; want one", len(drain))
	}
	fields := drain[0].ContextMap()
	if fields["doc_id"] != "large" || fields["children"] != int64(2) || !reflect.DeepEqual(fields["kinds"], []any{"plan", "index"}) {
		t.Fatalf("drain line fields %v; want doc_id large, children 2, kinds [plan index]", fields)
	}
	x.release()
	if _, exclusive, _ := e.state(); exclusive {
		t.Fatal("exclusive still held after release")
	}
}

// E1 writer preference: a shared take after a pending exclusive waits, even
// with other holders in flight, and proceeds once the exclusive released.
func TestChildExclusionPendingExclusiveBlocksNewSharedTakes(t *testing.T) {
	e := NewChildExclusion()
	a := takeShared(e, context.Background(), "plan", "doc-a")
	if !returned(a.done) {
		t.Fatal("shared take never returned")
	}
	x := takeExclusive(e, context.Background(), "large")
	if !stillWaiting(x.done) {
		t.Fatal("exclusive taken beside a shared holder")
	}
	c := takeShared(e, context.Background(), "canonical", "doc-c")
	if !stillWaiting(c.done) {
		t.Fatal("a shared take passed a pending exclusive")
	}
	a.release()
	if !returned(x.done) || x.err != nil {
		t.Fatalf("exclusive: %v; want taken once the holder released", x.err)
	}
	if !stillWaiting(c.done) {
		t.Fatal("a shared take passed a held exclusive")
	}
	x.release()
	if !returned(c.done) || c.err != nil {
		t.Fatalf("shared after the exclusive: %v; want taken", c.err)
	}
	c.release()
}

// E1 pending exclusive cancelled: after its context is cancelled, a new
// shared take proceeds at once beside the holder that blocked it.
func TestChildExclusionCancelledPendingExclusiveClearsThePreference(t *testing.T) {
	e := NewChildExclusion()
	a := takeShared(e, context.Background(), "plan", "doc-a")
	if !returned(a.done) {
		t.Fatal("shared take never returned")
	}
	ctx, cancel := context.WithCancel(context.Background())
	x := takeExclusive(e, ctx, "large")
	if !stillWaiting(x.done) {
		t.Fatal("exclusive taken beside a shared holder")
	}
	cancel()
	if !returned(x.done) || !errors.Is(x.err, context.Canceled) {
		t.Fatalf("cancelled exclusive: %v; want the context error", x.err)
	}
	c := takeShared(e, context.Background(), "canonical", "doc-c")
	if !returned(c.done) || c.err != nil {
		t.Fatalf("shared after the cancelled exclusive: %v; want taken at once", c.err)
	}
	if shared, exclusive, pending := e.state(); shared != 2 || exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d; want 2, false, 0", shared, exclusive, pending)
	}
}

// E1 holder token: a shared take under the exclusive owner's context passes;
// one under another context, or under a released owner's, waits.
func TestChildExclusionOwnerTokenPasses(t *testing.T) {
	e := NewChildExclusion()
	stale, staleRelease, err := e.Exclusive(context.Background(), "earlier")
	if err != nil {
		t.Fatal(err)
	}
	staleRelease()
	x := takeExclusive(e, context.Background(), "large")
	if !returned(x.done) || x.err != nil {
		t.Fatalf("exclusive: %v", x.err)
	}
	own := takeShared(e, x.ctx, "plan", "large")
	if !returned(own.done) || own.err != nil {
		t.Fatalf("shared under the owner's token: %v; want passed", own.err)
	}
	own.release()
	other := takeShared(e, context.Background(), "plan", "doc-o")
	staleTake := takeShared(e, stale, "plan", "earlier")
	if !stillWaiting(other.done) || !stillWaiting(staleTake.done) {
		t.Fatal("a shared take without the owner's token passed the exclusive")
	}
	x.release()
	if !returned(other.done) || !returned(staleTake.done) || other.err != nil || staleTake.err != nil {
		t.Fatalf("shared takes after the release: %v, %v", other.err, staleTake.err)
	}
}

// E1 wait + stop: a wait ended by a plain cancel returns the context error,
// not a lost lease; a cancel with another cause (a preempted look-ahead)
// keeps the context error with that cause.
func TestChildExclusionWaitReturnsTheContextError(t *testing.T) {
	for name, cause := range map[string]error{"stop": nil, "preempted": errPreempted} {
		t.Run(name, func(t *testing.T) {
			e := NewChildExclusion()
			_, release, err := e.Exclusive(context.Background(), "large")
			if err != nil {
				t.Fatal(err)
			}
			defer release()
			ctx, cancel := context.WithCancelCause(context.Background())
			s := takeShared(e, ctx, "plan", "doc-s")
			if !stillWaiting(s.done) {
				t.Fatal("a shared take passed the exclusive")
			}
			cancel(cause)
			if !returned(s.done) || !errors.Is(s.err, context.Canceled) || LeaseLost(ctx, s.err) {
				t.Fatalf("err = %v; want context.Canceled, no lost lease", s.err)
			}
			if cause != nil && !errors.Is(s.err, cause) {
				t.Fatalf("err = %v; want the cause %v in the chain", s.err, cause)
			}
			if shared, _, _ := e.state(); shared != 0 {
				t.Fatalf("holders %d after a cancelled wait; want 0", shared)
			}
		})
	}
}

// E1 wait + lapsed lease: a wait ended by a lost lease returns errLeaseLost
// from the lock itself, without context.Canceled in the chain; for a shared
// and for an exclusive wait.
func TestChildExclusionWaitReturnsALostLease(t *testing.T) {
	t.Run("shared", func(t *testing.T) {
		e := NewChildExclusion()
		_, release, err := e.Exclusive(context.Background(), "large")
		if err != nil {
			t.Fatal(err)
		}
		defer release()
		ctx, cancel := context.WithCancelCause(context.Background())
		s := takeShared(e, ctx, "plan", "doc-s")
		if !stillWaiting(s.done) {
			t.Fatal("a shared take passed the exclusive")
		}
		cancel(errLeaseLost)
		if !returned(s.done) || !errors.Is(s.err, errLeaseLost) || errors.Is(s.err, context.Canceled) {
			t.Fatalf("err = %v; want errLeaseLost without context.Canceled", s.err)
		}
	})
	t.Run("exclusive", func(t *testing.T) {
		e := NewChildExclusion()
		release, err := e.Shared(context.Background(), "plan", "doc-a")
		if err != nil {
			t.Fatal(err)
		}
		defer release()
		ctx, cancel := context.WithCancelCause(context.Background())
		x := takeExclusive(e, ctx, "large")
		if !stillWaiting(x.done) {
			t.Fatal("exclusive taken beside a shared holder")
		}
		cancel(errLeaseLost)
		if !returned(x.done) || !errors.Is(x.err, errLeaseLost) || errors.Is(x.err, context.Canceled) {
			t.Fatalf("err = %v; want errLeaseLost without context.Canceled", x.err)
		}
		if _, _, pending := e.state(); pending != 0 {
			t.Fatalf("pending %d after the lost lease; want 0", pending)
		}
	})
}

exec
/bin/bash -lc "rtk proxy sed -n '1,265p' internal/ingestion/forkrun/exclusion_entries_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// Pins of the child exclusion's wiring (p5_u2_exclusive_large_design.md E2):
// every ProcessSidecar entry holds it shared around its child, before any
// Kvrocks lease; Runner.Run holds it exclusive around a large document,
// after the gate and before the source read, and its own children pass; the
// waits end with the caller's context on every path that reaches them.

const exclusionHelperEnv = "FORKRUN_EXCLUSION_HELPER"

// TestForkExclusionHelperProcess is a fake sidecar of any mode: it reads its
// request, records that it started in the file the environment names, and
// waits to be killed.
func TestForkExclusionHelperProcess(t *testing.T) {
	seen := os.Getenv(exclusionHelperEnv)
	if seen == "" {
		return
	}
	if _, err := io.ReadAll(os.Stdin); err != nil {
		os.Exit(2)
	}
	if os.WriteFile(seen, []byte("started"), 0o600) != nil {
		os.Exit(3)
	}
	time.Sleep(time.Minute)
	os.Exit(5)
}

// blockingChild is the helper's command and the file it writes once started.
func blockingChild(t *testing.T) (visioncanonical.Command, string) {
	t.Helper()
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	seen := filepath.Join(t.TempDir(), "seen")
	return visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkExclusionHelperProcess$"},
		Env: []string{exclusionHelperEnv + "=" + seen}}, seen
}

// started reports whether the helper wrote seen within exclusionWait.
func started(seen string) bool {
	for deadline := time.Now().Add(exclusionWait); time.Now().Before(deadline); time.Sleep(5 * time.Millisecond) {
		if _, err := os.Stat(seen); err == nil {
			return true
		}
	}
	return false
}

// entrySidecar is a ProcessSidecar on lock whose Kvrocks locks come from reg
// and whose gateway talks to qdrantURL.
func entrySidecar(lock *ChildExclusion, reg *memLocks, command visioncanonical.Command, qdrantURL string) *ProcessSidecar {
	return &ProcessSidecar{Exclusion: lock, Command: command,
		Limits:    Limits{Plan: testLimits(), Canonical: testLimits(), Index: testIndexLimits(), Enrich: testIndexLimits(), VisualGraph: testIndexLimits()},
		QdrantURL: qdrantURL, HTTPClient: http.DefaultClient, State: noState{}, Tasks: noTasks{},
		RemoveObj:      func(context.Context, string, string) error { return nil },
		CollectionLock: func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
		VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
		LockTTL:        time.Minute, LockRenewEvery: 10 * time.Second, StopTimeout: 5 * time.Second}
}

// planInputs is a valid plan request of the fixture document.
func planInputs() visioncanonical.PlanRequest {
	in := testInput()
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: *in.Task.PipelineLogID}
	return planRequest(in, scope, visioncanonical.Source{Name: "doc.pdf", SHA256: "x", BytesB64: ""}, map[string]any{}, map[string]any{})
}

// plainIndexInputs is a valid index request and attempt of a range without
// vision or a chat model.
func plainIndexInputs() (visioncanonical.IndexRequest, IndexAttempt) {
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	return visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1", Scope: scope, Profile: "p",
			Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1"},
		IndexAttempt{CurrentGeneration: noSettingsChange, Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1",
			DocEnabled: true, Chunks: []json.RawMessage{row}}
}

// enrichUpstream is a Qdrant with one text point of the enrich fixture's
// document.
func enrichUpstream(t *testing.T) *httptest.Server {
	t.Helper()
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	upstream := httptest.NewServer(q)
	t.Cleanup(upstream.Close)
	return upstream
}

// exclusionSidecar is the recorded sidecar of a run under the exclusion: each
// call is logged into reg with whether the exclusive is held, then served by
// the fake, by a hold, or by a real ProcessSidecar on the same lock.
type exclusionSidecar struct {
	*fakeSidecar
	lock *ChildExclusion
	reg  *memLocks
	// real serves the entries named true.
	real                               *ProcessSidecar
	realPlan, realCanonical, realIndex bool
	// planHold, when set, blocks every fake plan until it is closed.
	planHold chan struct{}
	// planStarted is closed (once) when a plan reaches the hold.
	planStarted chan struct{}
	planOnce    sync.Once
}

func (s *exclusionSidecar) ChildExclusion() *ChildExclusion { return s.lock }

func (s *exclusionSidecar) note(kind string) {
	_, exclusive, _ := s.lock.state()
	s.reg.log(fmt.Sprintf("%s exclusive: %v", kind, exclusive))
}

func (s *exclusionSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	s.note("plan")
	if s.realPlan {
		return s.real.Plan(ctx, request)
	}
	if s.planHold != nil {
		s.planOnce.Do(func() { close(s.planStarted) })
		select {
		case <-s.planHold:
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	return s.fakeSidecar.Plan(ctx, request)
}

func (s *exclusionSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	s.note("canonical")
	if s.realCanonical {
		return s.real.Canonical(ctx, request, expected, workdir)
	}
	return s.fakeSidecar.Canonical(ctx, request, expected, workdir)
}

func (s *exclusionSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	s.note("index")
	if s.realIndex {
		return s.real.Index(ctx, request, attempt)
	}
	return s.fakeSidecar.Index(ctx, request, attempt)
}

// exclusionStore logs the source read with whether the exclusive is held.
type exclusionStore struct {
	*fakeStore
	lock *ChildExclusion
	reg  *memLocks
}

func (s exclusionStore) SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error) {
	_, exclusive, _ := s.lock.state()
	s.reg.log(fmt.Sprintf("source exclusive: %v", exclusive))
	return s.fakeStore.SourceBytes(ctx, doc)
}

// gateStateLock is the gate lock logging whether the exclusive is held when
// the gate is taken and when it is released.
type gateStateLock struct {
	Lock
	lock *ChildExclusion
	reg  *memLocks
}

func (l gateStateLock) AcquireWithin(ctx context.Context) (bool, error) {
	ok, err := l.Lock.AcquireWithin(ctx)
	if ok {
		_, exclusive, _ := l.lock.state()
		l.reg.log(fmt.Sprintf("exclusive at gate acquire: %v", exclusive))
	}
	return ok, err
}

func (l gateStateLock) Release(ctx context.Context) bool {
	_, exclusive, _ := l.lock.state()
	l.reg.log(fmt.Sprintf("exclusive at gate release: %v", exclusive))
	return l.Lock.Release(ctx)
}

// exclusionRunner is a runner over the recorded sidecar on lock, the gate on
// reg, and the logging store.
func exclusionRunner(t *testing.T, lock *ChildExclusion, reg *memLocks, fake *fakeSidecar) (*Runner, *exclusionSidecar) {
	t.Helper()
	store := gateStoreFixture()
	runner := testRunner(fake, store, &fakePurger{})
	sidecar := &exclusionSidecar{fakeSidecar: fake, lock: lock, reg: reg}
	runner.Sidecar = sidecar
	runner.Store = exclusionStore{fakeStore: store, lock: lock, reg: reg}
	runner.LockTTL, runner.LockRenewEvery = time.Minute, 10*time.Millisecond
	runner.LargeSourceLock = func(key string, wait time.Duration) Lock {
		return gateStateLock{Lock: reg.lock(key, wait), lock: lock, reg: reg}
	}
	return runner, sidecar
}

// runAsync runs Run in a goroutine; done carries its error.
func runAsync(runner *Runner, ctx context.Context) (done chan error) {
	done = make(chan error, 1)
	go func() {
		_, err := runner.Run(ctx, testInput(), nil)
		done <- err
	}()
	return done
}

func awaitRun(t *testing.T, done chan error) error {
	t.Helper()
	select {
	case err := <-done:
		return err
	case <-time.After(exclusionWait):
		t.Fatal("the run never returned")
		return nil
	}
}

func hasEvent(events []string, event string) bool {
	for _, e := range events {
		if e == event {
			return true
		}
	}
	return false
}

func indexOf(events []string, event string) int {
	for i, e := range events {
		if e == event {
			return i
		}
	}
	return -1
}

// noExclusionSidecar is a Sidecar without ChildExclusion().
type noExclusionSidecar struct{ Sidecar }

// E2 nil lock: on a sidecar without the exclusion every entry fails before
// its child; Run refuses a large document on a Sidecar without the lock
// before the source read.

exec
/bin/bash -lc "rtk proxy sed -n '266,591p' internal/ingestion/forkrun/exclusion_entries_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func TestEntriesRefuseWithoutTheChildExclusion(t *testing.T) {
	command, seen := blockingChild(t)
	reg := newMemLocks()
	sidecar := entrySidecar(nil, reg, command, enrichUpstream(t).URL)
	ctx := context.Background()
	if _, err := sidecar.Plan(ctx, planInputs()); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("plan: %v", err)
	}
	if _, err := sidecar.Canonical(ctx, []byte("{}"), visioncanonical.Expected{}, ""); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("canonical: %v", err)
	}
	request, attempt := plainIndexInputs()
	if _, err := sidecar.Index(ctx, request, attempt); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("index: %v", err)
	}
	var written []string
	enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
	if _, err := sidecar.Enrich(ctx, enrichRequest, enrichAttempt); !errors.Is(err, errNoChildExclusion) {
		t.Fatalf("enrich: %v", err)
	}
	e := newVGEnv(t)
	e.sidecar.Exclusion = nil
	run, err := e.run(ctx, acquireStep(), resultStep("ok", "", false))
	if !errors.Is(err, errNoChildExclusion) || run.Outcome != VisualGraphFailed || run.Mutated {
		t.Fatalf("visual graph: %v, outcome %v, mutated %v", err, run.Outcome, run.Mutated)
	}
	if _, err := os.Stat(seen); err == nil || len(reg.snapshot()) != 0 {
		t.Fatalf("a child started (%v) or a lock was taken (%v) without the exclusion", err == nil, reg.snapshot())
	}

	lowerLargeSource(t)
	for name, sidecar := range map[string]Sidecar{
		"no method": noExclusionSidecar{&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}},
		"nil lock":  &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)},
	} {
		t.Run(name, func(t *testing.T) {
			reg := newMemLocks()
			fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
			runner, _ := exclusionRunner(t, NewChildExclusion(), reg, fake)
			runner.Sidecar = sidecar
			_, err := runner.Run(context.Background(), testInput(), nil)
			if !errors.Is(err, errNoChildExclusion) || fake.planned != 0 {
				t.Fatalf("err = %v, plans %d; want refused", err, fake.planned)
			}
			if events := reg.snapshot(); len(events) != 4 || events[1] != "exclusive at gate acquire: false" || hasEvent(events, "source exclusive: false") {
				t.Fatalf("events = %v; want the gate taken and released around the refusal, no read", events)
			}
		})
	}
}

// E2 each entry holds shared while its child runs: Plan, Index and Enrich
// hold it from before the child started until after it returned (Canonical:
// TestCanonicalHoldsSharedAroundTheChild, VisualGraph:
// TestVisualGraphHoldsSharedAroundTheChild).
func TestEntriesHoldSharedAroundTheChild(t *testing.T) {
	var written []string
	enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
	indexRequest, indexAttempt := plainIndexInputs()
	// Enrich reports a killed child in its EnrichCall, not as an error.
	for name, c := range map[string]struct {
		call  func(ctx context.Context, s *ProcessSidecar) error
		fails bool
	}{
		"plan": {func(ctx context.Context, s *ProcessSidecar) error { _, err := s.Plan(ctx, planInputs()); return err }, true},
		"index": {func(ctx context.Context, s *ProcessSidecar) error {
			_, err := s.Index(ctx, indexRequest, indexAttempt)
			return err
		}, true},
		"enrich": {func(ctx context.Context, s *ProcessSidecar) error {
			_, err := s.Enrich(ctx, enrichRequest, enrichAttempt)
			return err
		}, false},
	} {
		t.Run(name, func(t *testing.T) {
			command, seen := blockingChild(t)
			lock := NewChildExclusion()
			sidecar := entrySidecar(lock, newMemLocks(), command, enrichUpstream(t).URL)
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			done := make(chan error, 1)
			go func() { done <- c.call(ctx, sidecar) }()
			if !started(seen) {
				t.Fatal("the child never started")
			}
			if shared, exclusive, _ := lock.state(); shared != 1 || exclusive {
				t.Fatalf("holders %d, exclusive %v while the child runs; want 1, false", shared, exclusive)
			}
			cancel()
			select {
			case err := <-done:
				if c.fails && err == nil {
					t.Fatal("the killed child succeeded")
				}
			case <-time.After(exclusionWait):
				t.Fatal("the entry never returned after the stop")
			}
			if shared, _, _ := lock.state(); shared != 0 {
				t.Fatalf("holders %d after the call; want 0", shared)
			}
		})
	}
}

// E2 each entry holds shared while its child runs: Canonical with a request
// that reaches the child.
func TestCanonicalHoldsSharedAroundTheChild(t *testing.T) {
	command, seen := blockingChild(t)
	lock := NewChildExclusion()
	sidecar := entrySidecar(lock, newMemLocks(), command, "http://qdrant.invalid")
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	runner := testRunner(fake, gateStoreFixture(), &fakePurger{})
	runner.Sidecar = processCanonical{fakeSidecar: fake, process: sidecar}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := runAsync(runner, ctx)
	if !started(seen) {
		t.Fatal("the child never started")
	}
	if shared, exclusive, _ := lock.state(); shared != 1 || exclusive {
		t.Fatalf("holders %d, exclusive %v while the child runs; want 1, false", shared, exclusive)
	}
	cancel()
	if err := awaitRun(t, done); !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v; want the stop", err)
	}
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after the run; want 0", shared)
	}
}

// E2 each entry holds shared while its child runs: VisualGraph.
func TestVisualGraphHoldsSharedAroundTheChild(t *testing.T) {
	e := newVGEnv(t)
	lock := NewChildExclusion()
	e.sidecar.Exclusion = lock
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var shared int
	var exclusive bool
	e.barriers["observe"] = func() {
		shared, exclusive, _ = lock.state()
		cancel()
	}
	run, err := e.run(ctx, barrierStep("observe"), acquireStep(), resultStep("ok", "", false))
	if !errors.Is(err, context.Canceled) || run.Outcome != VisualGraphShutdown {
		t.Fatalf("err %v, outcome %v", err, run.Outcome)
	}
	if shared != 1 || exclusive {
		t.Fatalf("holders %d, exclusive %v while the child ran; want 1, false", shared, exclusive)
	}
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after the call; want 0", shared)
	}
}

// E2 shared before the leases: an Index blocked at shared holds no vision
// lease and an Enrich blocked at shared holds no tenant lock; each takes its
// lease once the exclusive released.
func TestEntriesTakeSharedBeforeTheirLeases(t *testing.T) {
	var written []string
	enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
	idle, _ := idleQdrant(t)
	// Enrich reports its child's start failure in its EnrichCall, not as an
	// error.
	for name, c := range map[string]struct {
		call   func(ctx context.Context, s *ProcessSidecar) error
		lease  string
		qdrant string
		fails  bool
	}{
		"index": {func(ctx context.Context, s *ProcessSidecar) error {
			request, attempt := visionIndexInputs("t1")
			_, err := s.Index(ctx, request, attempt)
			return err
		}, "acquire " + VisionRuntimeLease, idle.URL, true},
		"enrich": {func(ctx context.Context, s *ProcessSidecar) error {
			_, err := s.Enrich(ctx, enrichRequest, enrichAttempt)
			return err
		}, "acquire " + IntentKey(IndexLockKey("ragflow_t1")), enrichUpstream(t).URL, false},
	} {
		t.Run(name, func(t *testing.T) {
			lock := NewChildExclusion()
			reg := newMemLocks()
			sidecar := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, c.qdrant)
			_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
			if err != nil {
				t.Fatal(err)
			}
			done := make(chan error, 1)
			go func() { done <- c.call(context.Background(), sidecar) }()
			if !stillWaiting(doneOf(done)) {
				t.Fatal("the entry returned under the exclusive")
			}
			if events := reg.snapshot(); len(events) != 0 {
				t.Fatalf("lock events %v while blocked at shared; want none", events)
			}
			releaseExclusive()
			select {
			case err := <-done:
				if (c.fails && err == nil) || errors.Is(err, context.Canceled) {
					t.Fatalf("err = %v; want the child's start failure", err)
				}
			case <-time.After(exclusionWait):
				t.Fatal("the entry never returned after the release")
			}
			if events := reg.snapshot(); len(events) == 0 || events[0] != c.lease {
				t.Fatalf("lock events %v; want %s first", events, c.lease)
			}
		})
	}
}

// doneOf is a done channel closed once errs delivers; errs keeps its value.
func doneOf(errs chan error) <-chan struct{} {
	done := make(chan struct{})
	go func() {
		err := <-errs
		errs <- err
		close(done)
	}()
	return done
}

// E2 deadlock cell: an ordinary Index already holding the vision lease while
// the large run waits exclusive completes; the large run then proceeds.
func TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun(t *testing.T) {
	lowerLargeSource(t)
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	lock := NewChildExclusion()
	reg := newMemLocks()
	server, q := idleQdrant(t)
	index := leaseSidecar(t, reg, server.URL, executable, time.Second)
	index.Exclusion = lock
	indexCtx, stopIndex := context.WithCancel(context.Background())
	defer stopIndex()
	indexDone := make(chan error, 1)
	request, attempt := visionIndexInputs("t1")
	go func() { _, err := index.Index(indexCtx, request, attempt); indexDone <- err }()
	select {
	case <-q.upserted:
	case <-time.After(20 * time.Second):
		t.Fatal("the range never reached the gateway")
	}
	runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	runDone := runAsync(runner, context.Background())
	if !stillWaiting(doneOf(runDone)) || hasEvent(reg.snapshot(), "source exclusive: true") {
		t.Fatalf("the large run read its source beside an index child: %v", reg.snapshot())
	}
	if _, _, pending := lock.state(); pending != 1 {
		t.Fatalf("pending %d; want the large run waiting", pending)
	}
	stopIndex()
	if err := <-indexDone; err == nil {
		t.Fatal("the stopped index succeeded")
	}
	if err := awaitRun(t, runDone); err != nil {
		t.Fatal(err)
	}
	events := reg.snapshot()
	if released, read := indexOf(events, "release "+VisionRuntimeLease), indexOf(events, "source exclusive: true"); released < 0 || read < released {
		t.Fatalf("events = %v; want the vision lease released before the large run's read", events)
	}
}

// E2 large run: exclusive taken after the gate and before the source read,
// held through every child, released when Run returns and before the gate;
// on success and on failure.
func TestRunHoldsExclusiveInsideTheGateAroundALargeSource(t *testing.T) {
	lowerLargeSource(t)
	for name, indexErr := range map[string]error{"success": nil, "failure": errors.New("index process exited 1")} {
		t.Run(name, func(t *testing.T) {
			lock := NewChildExclusion()
			reg := newMemLocks()
			runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), indexErr: indexErr})
			_, err := runner.Run(context.Background(), testInput(), nil)
			want := []string{"acquire " + LargeSourceLease, "exclusive at gate acquire: false", "source exclusive: true", "plan exclusive: true",
				"canonical exclusive: true", "index exclusive: true", "canonical exclusive: true", "index exclusive: true",
				"exclusive at gate release: false", "release " + LargeSourceLease}
			if indexErr != nil {
				want = append(want[:6:6], want[8:]...)
			}
			if !errors.Is(err, indexErr) || !reflect.DeepEqual(reg.snapshot(), want) {
				t.Fatalf("err = %v, events = %v; want %v", err, reg.snapshot(), want)
			}
			if shared, exclusive, pending := lock.state(); shared != 0 || exclusive || pending != 0 {
				t.Fatalf("holders %d, exclusive %v, pending %d after the run; want nothing held", shared, exclusive, pending)
			}
		})
	}
}

// E2 large run's own children: the plan, canonical and index entries of the
// real sidecar pass under the run's exclusive (the owner on the context),
// each reaching its child.
func TestTheLargeRunsOwnChildrenPassUnderItsExclusive(t *testing.T) {
	lowerLargeSource(t)
	for _, entry := range []string{"plan", "canonical", "index"} {
		t.Run(entry, func(t *testing.T) {
			lock := NewChildExclusion()
			reg := newMemLocks()
			server, _ := idleQdrant(t)
			real := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, server.URL)
			runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
			sidecar.real = real
			sidecar.realPlan, sidecar.realCanonical, sidecar.realIndex = entry == "plan", entry == "canonical", entry == "index"
			err := awaitRun(t, runAsync(runner, context.Background()))
			if err == nil || errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
				t.Fatalf("err = %v; want the child's start failure", err)
			}
			if !hasEvent(reg.snapshot(), entry+" exclusive: true") {
				t.Fatalf("events = %v; want the %s entry called under the exclusive", reg.snapshot(), entry)
			}
			if entry == "index" && !hasEvent(reg.snapshot(), "acquire "+IndexLockKey(TenantCollection("trial-tenant"))) {
				t.Fatalf("events = %v; want the index entry past shared at its tenant lock", reg.snapshot())
			}
		})
	}
}

// E2 ordinary arrives under exclusive: an ordinary entry waits, the wait is
// logged with both ids and its length, and the entry starts after Run
// returned.

exec
/bin/bash -lc "rtk proxy sed -n '592,817p' internal/ingestion/forkrun/exclusion_entries_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func TestAnOrdinaryChildWaitsForTheLargeRun(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	lock := NewChildExclusion()
	reg := newMemLocks()
	runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	sidecar.planHold, sidecar.planStarted = make(chan struct{}), make(chan struct{})
	runDone := runAsync(runner, context.Background())
	select {
	case <-sidecar.planStarted:
	case <-time.After(exclusionWait):
		t.Fatal("the large run never reached its plan")
	}
	ordinary := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
	request := planInputs()
	request.Scope.DocID = "ordinary"
	ordinaryDone := make(chan error, 1)
	go func() {
		_, err := ordinary.Plan(context.Background(), request)
		reg.log("ordinary plan returned")
		ordinaryDone <- err
	}()
	if !stillWaiting(doneOf(ordinaryDone)) {
		t.Fatal("the ordinary plan ran beside the large run")
	}
	close(sidecar.planHold)
	if err := awaitRun(t, runDone); err != nil {
		t.Fatal(err)
	}
	reg.log("large run returned")
	select {
	case err := <-ordinaryDone:
		if err == nil || errors.Is(err, context.Canceled) {
			t.Fatalf("ordinary plan: %v; want the child's start failure", err)
		}
	case <-time.After(exclusionWait):
		t.Fatal("the ordinary plan never returned")
	}
	events := reg.snapshot()
	if large, ordinary := indexOf(events, "large run returned"), indexOf(events, "ordinary plan returned"); ordinary < large {
		t.Fatalf("events = %v; want the ordinary plan after the large run returned", events)
	}
	waits := logLines(logs, "fork profile: child waits for the exclusive large run")
	if len(waits) != 1 {
		t.Fatalf("wait lines %d; want one", len(waits))
	}
	if fields := waits[0].ContextMap(); fields["doc_id"] != "ordinary" || fields["kind"] != "plan" || fields["large_doc_id"] != "docling_outline" {
		t.Fatalf("wait line fields %v", fields)
	}
	waited := logLines(logs, "fork profile: child waited for the exclusive large run")
	if len(waited) != 1 || waited[0].ContextMap()["wait_seconds"].(float64) <= 0 {
		t.Fatalf("wait-end lines %v; want one with the wait in seconds", waited)
	}
}

// E2 large arrives during an in-flight child: the large run waits, the drain
// is logged, and the run starts right after that child returned.
func TestTheLargeRunWaitsForAnInFlightChild(t *testing.T) {
	lowerLargeSource(t)
	logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
	lock := NewChildExclusion()
	reg := newMemLocks()
	command, seen := blockingChild(t)
	ordinary := entrySidecar(lock, reg, command, "http://qdrant.invalid")
	ordinaryCtx, stopOrdinary := context.WithCancel(context.Background())
	defer stopOrdinary()
	ordinaryDone := make(chan error, 1)
	request := planInputs()
	request.Scope.DocID = "ordinary"
	go func() {
		_, err := ordinary.Plan(ordinaryCtx, request)
		reg.log("ordinary plan returned")
		ordinaryDone <- err
	}()
	if !started(seen) {
		t.Fatal("the ordinary child never started")
	}
	runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	runDone := runAsync(runner, context.Background())
	if !stillWaiting(doneOf(runDone)) || hasEvent(reg.snapshot(), "source exclusive: true") {
		t.Fatalf("the large run read its source beside a child: %v", reg.snapshot())
	}
	stopOrdinary()
	if err := awaitRun(t, runDone); err != nil {
		t.Fatal(err)
	}
	<-ordinaryDone
	events := reg.snapshot()
	if returned, read := indexOf(events, "ordinary plan returned"), indexOf(events, "source exclusive: true"); returned < 0 || read < returned {
		t.Fatalf("events = %v; want the child returned before the large run's read", events)
	}
	drain := logLines(logs, "fork profile: large run waits for children to return")
	if len(drain) != 1 {
		t.Fatalf("drain lines %d; want one", len(drain))
	}
	if fields := drain[0].ContextMap(); fields["doc_id"] != "docling_outline" || fields["children"] != int64(1) || !reflect.DeepEqual(fields["kinds"], []any{"plan"}) {
		t.Fatalf("drain line fields %v", fields)
	}
}

// E2 ordinary wait + stop / lost run lease: an ordinary run blocked at its
// plan's shared take returns the context error on a stop, and a lost lease
// (never context.Canceled) when its run lease lapsed.
func TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext(t *testing.T) {
	for name, cause := range map[string]error{"stop": context.Canceled, "lost run lease": errLeaseLost} {
		t.Run(name, func(t *testing.T) {
			lock := NewChildExclusion()
			reg := newMemLocks()
			runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
			sidecar.real = entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
			sidecar.realPlan = true
			_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
			if err != nil {
				t.Fatal(err)
			}
			defer releaseExclusive()
			ctx, cancel := context.WithCancelCause(context.Background())
			done := runAsync(runner, ctx)
			if !stillWaiting(doneOf(done)) {
				t.Fatal("the ordinary run passed the exclusive")
			}
			cancel(cause)
			err = awaitRun(t, done)
			if cause == errLeaseLost {
				if !LeaseLost(ctx, err) || errors.Is(err, context.Canceled) {
					t.Fatalf("err = %v; want a lost lease without context.Canceled", err)
				}
				return
			}
			if !errors.Is(err, context.Canceled) || LeaseLost(ctx, err) {
				t.Fatalf("err = %v; want the context error", err)
			}
		})
	}
}

// E2 large wait + stop / lost gate lease: a large run blocked at exclusive
// returns the context error on a stop; a gate lease lost during the wait is a
// lost lease through leaseError, never a user stop.
func TestALargeRunBlockedAtExclusiveEndsWithItsContext(t *testing.T) {
	lowerLargeSource(t)
	for _, name := range []string{"stop", "lost gate lease"} {
		t.Run(name, func(t *testing.T) {
			lock := NewChildExclusion()
			reg := newMemLocks()
			releaseShared, err := lock.Shared(context.Background(), "plan", "ordinary")
			if err != nil {
				t.Fatal(err)
			}
			defer releaseShared()
			runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
			renew := &atomic.Bool{}
			renew.Store(true)
			if name == "lost gate lease" {
				runner.LockTTL, runner.LockRenewEvery = 60*time.Millisecond, 20*time.Millisecond
				runner.LargeSourceLock = func(key string, wait time.Duration) Lock {
					return lapsingLock{Lock: reg.lock(key, wait), renew: renew}
				}
			}
			parent, cancel := context.WithCancel(context.Background())
			defer cancel()
			done := runAsync(runner, parent)
			if !stillWaiting(doneOf(done)) || hasEvent(reg.snapshot(), "source exclusive: true") {
				t.Fatal("the large run passed a shared holder")
			}
			if name == "stop" {
				cancel()
				if err := awaitRun(t, done); !errors.Is(err, context.Canceled) || LeaseLost(parent, err) {
					t.Fatalf("err = %v; want the context error", err)
				}
			} else {
				renew.Store(false)
				if err := awaitRun(t, done); !LeaseLost(parent, err) || errors.Is(err, context.Canceled) {
					t.Fatalf("err = %v; want a lost lease without context.Canceled", err)
				}
			}
			if _, exclusive, pending := lock.state(); exclusive || pending != 0 {
				t.Fatalf("exclusive %v, pending %d after the wait ended; want nothing", exclusive, pending)
			}
			if events := reg.snapshot(); events[len(events)-1] != "release "+LargeSourceLease {
				t.Fatalf("events = %v; want the gate released", events)
			}
		})
	}
}

// E2 backfill, large document: with the gate free the backfill's plan runs
// under shared only, never exclusive (the accepted exception); with the gate
// held it is ErrLargeSourceBusy before any plan
// (TestBackfillLeavesTheMarkerWhileTheGateIsHeld).
func TestBackfillPlansALargeSourceUnderSharedOnly(t *testing.T) {
	lowerLargeSource(t)
	reg := newMemLocks()
	backfill, _ := gateBackfill(t, reg)
	command, seen := blockingChild(t)
	lock := NewChildExclusion()
	backfill.Planner = entrySidecar(lock, reg, command, "http://qdrant.invalid")
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { _, _, err := backfill.Queue(ctx, "doc-1"); done <- err }()
	if !started(seen) {
		t.Fatal("the plan child never started")
	}
	if shared, exclusive, pending := lock.state(); shared != 1 || exclusive || pending != 0 {
		t.Fatalf("holders %d, exclusive %v, pending %d during the backfill's plan; want 1, false, 0", shared, exclusive, pending)
	}
	if events := reg.snapshot(); !reflect.DeepEqual(events, []string{"acquire " + LargeSourceLease, "source"}) {
		t.Fatalf("events = %v; want the gate and the read", events)
	}
	cancel()
	select {
	case err := <-done:
		if err == nil {
			t.Fatal("the stopped backfill queued")
		}
	case <-time.After(exclusionWait):
		t.Fatal("Queue never returned")
	}
	if shared, _, _ := lock.state(); shared != 0 {
		t.Fatalf("holders %d after Queue; want 0", shared)
	}
}

// E2 backfill, small document: its plan is blocked behind a large run; an
// ingestor stop ends the wait and ResolveMarker leaves the marker uncounted.

exec
/bin/bash -lc "rtk rg -n 'test-manual|GO_LAB_BUILD|GO_TEST|go test|--test|lld' build.sh" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
43 matches in 1 files:

35:# The go test calls below predate `go build`, so they spell tags both
864:# cannot merge. Use lld (LLVM linker) which handles them correctly.
870:if ! command -v ld.lld >/dev/null 2>&1; then
871:echo -e "${RED}Error: ld.lld not found. Install with: sudo apt install lld-20...
872:echo "  lld is required to static-link Chromium-built pdfium (.eh_frame format)"
878:-fuse-ld=lld -Wl,--allow-multiple-definition"
1018:# forwarded to `go test`, e.g. `./build.sh --test -run TestFoo ./internal/adm...
1035:go test -tags "cgo,static${EXTRA_TAGS_COMMA}" -count=1 "$@"
1053:go test -tags "cgo,static${EXTRA_TAGS_COMMA}" -count=1 ./internal/deepdoc/nat...
1092:go test -tags "cgo static integration fetch_testdata${EXTRA_TAGS_SPACE}" -cou...
1098:go test -tags "cgo static integration fetch_testdata${EXTRA_TAGS_SPACE}" -rac...
1105:go test -tags "cgo static integration fetch_testdata${EXTRA_TAGS_SPACE}" -rac...
1118:# `./build.sh --test-integration -run TestFoo ./internal/engine/...`.
1136:go test -tags "${tags} static${EXTRA_TAGS_SPACE}" -count=1 "$@"
1204:--test, -t      Run Go unit tests (no build tag). Sets up the CGO env and
1207:Extra args are forwarded to `go test`, e.g.
1208:`$0 --test -run TestFoo ./internal/admin/...`
1209:--test-integration   Run Go tests tagged 'integration' (need real services,
1211:`$0 --test-integration ./internal/engine/...`
1212:--test-integration-go  Run ONLY the generic 'integration' tier (MySQL/MinIO/
1216:backend job. e.g. `$0 --test-integration-go ./internal/storage/...`
1217:--test-e2e           Run Go tests tagged 'e2e' (full-pipeline, heavy).
1218:--test-manual        Run Go tests tagged 'manual' (very slow; local opt-in
1220:--test-all           Run 'integration' + 'e2e' tests (excludes 'manual').
1221:--test-native        Run the in-process (Go) DeepDoc backend tests tagged
  +18 more in build.sh

exec
/bin/bash -lc 'rtk bash build.sh --test ./internal/ingestion/forkrun/...' in /home/jo/rf/ragflow_go-excl
 exited 1 in 0ms:
[0;32m=== RAGFlow Go Server Build Script ===[0m

[1;33m>>> Checking go dependencies[0m
✓ Required tools are available

[1;33m>>> Checking ONNX Runtime version consistency[0m
[0;32m✓ ONNX Runtime native version consistent: 1.29.0[0m

[1;33m>>> Running Go tests[0m
check if the cl100k_base BPE table exists at /home/jo/rf/ragflow_go-excl/deps/cl100k_base.tiktoken
curl: (6) Could not resolve host: openaipublic.blob.core.windows.net
  [1;33mcl100k_base BPE table NOT provisioned[0m (offline, or the network is blocked)
  internal/tokenizer panics on a missing table by design, so every test that
  counts tokens will fail loudly. Recover with any of:
    - re-run this command (a transient network error usually clears);
    - curl -fsSL -o deps/cl100k_base.tiktoken https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken
    - or point TIKTOKEN_CACHE_DIR at a directory holding the table.

[1;33m>>> Checking office_oxide native library[0m
check if dep office_oxide exists in /home/jo/ragflow-native-libs/office_oxide or /opt/ragflow-native-libs/office_oxide
  office_oxide not found in system or user cache
[0;31mError: office_oxide native library not found[0m
  Expected: /home/jo/ragflow-native-libs/office_oxide/lib/liboffice_oxide.a
  Run: uv run tools/scripts/download_dev_deps.py
  Or manually download: https://github.com/yfedoseev/office_oxide/releases/download/v0.1.16/native-linux-x86_64.tar.gz

exec
/bin/bash -lc "rtk proxy sed -n '1018,1040p' build.sh" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
# forwarded to `go test`, e.g. `./build.sh --test -run TestFoo ./internal/admin/...`.
run_go_tests() {
    print_section "Running Go tests"

    # The tokenizer panics instead of counting 0 when the cl100k table is
    # missing, so provision it before the tests, as CI does. Non-fatal: without
    # it only the token-counting tests fail, and they say why.
    _ensure_cl100k_table || true

    cd "$PROJECT_ROOT"
    setup_cgo_env

    if [ "$#" -eq 0 ]; then
        set -- ./...
    fi
    GOPROXY=${GOPROXY:-https://goproxy.cn,https://proxy.golang.org,direct} CGO_ENABLED=1 \
        CGO_CFLAGS="$CGO_CFLAGS" CGO_LDFLAGS="$CGO_LDFLAGS" \
        go test -tags "cgo,static${EXTRA_TAGS_COMMA}" -count=1 "$@"

    run_native_tests
}

# Run the unit tests of the native package (DeepDoc det/DLA/TSR/OCR-rec Go

exec
/bin/bash -lc "rtk proxy sed -n '590,610p' internal/ingestion/forkrun/sidecar.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
}

// leaseError reports a call that ended because the lease was lost as
// errLeaseLost, which does not wrap context.Canceled.
func leaseError(held context.Context, err error) error {
	if err != nil && errors.Is(context.Cause(held), errLeaseLost) {
		return fmt.Errorf("%w (index call: %v)", errLeaseLost, err)
	}
	return err
}

exec
/bin/bash -lc "rtk proxy sed -n '1,110p' internal/ingestion/forkrun/lease.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
package forkrun

import (
	"context"
	"errors"
	"time"

	"ragflow/internal/engine/kvrocks"
)

// Lock is the part of a Kvrocks DistributedLock a lease needs.
type Lock interface {
	AcquireWithin(ctx context.Context) (bool, error)
	Renew(ctx context.Context) bool
	Release(ctx context.Context) bool
}

// ErrLeaseUnavailable reports that another holder has the lease.
var ErrLeaseUnavailable = errors.New("fork profile: lease held elsewhere")

// errLeaseLost is the cancellation cause when renewal stopped succeeding.
var errLeaseLost = errors.New("fork profile: lease lost")

// A fork-profile document's run lease ("forkrun_<doc_id>", rebase invariant
// L24) is held by its run and by every purge of its output, so a purge never
// removes what a live run still writes.
const (
	RunLeaseTTL   = 5 * time.Minute
	RunLeaseRenew = time.Minute
)

// RunLocks returns the lock behind a document's run lease. Tests replace it.
var RunLocks = func(docID, owner string) (Lock, error) {
	client := kvrocks.Get()
	if client == nil {
		return nil, errors.New("fork profile: no Kvrocks client for the run lease")
	}
	return client.NewLock("forkrun_"+docID, owner, RunLeaseTTL, time.Second), nil
}

// HoldRunLease takes the document's run lease; ErrLeaseUnavailable means a run
// or purge of the document holds it.
func HoldRunLease(ctx context.Context, docID, owner string) (context.Context, func(), error) {
	lock, err := RunLocks(docID, owner)
	if err != nil {
		return nil, nil, err
	}
	return hold(ctx, lock, RunLeaseTTL, RunLeaseRenew)
}

// HoldLease acquires lock and renews it until release is called; the returned
// context is cancelled with a lease-lost cause when the lease may have expired.
func HoldLease(ctx context.Context, lock Lock, ttl, renewEvery time.Duration) (context.Context, func(), error) {
	return hold(ctx, lock, ttl, renewEvery)
}

// LeaseLost reports whether ctx (or its error chain) ended because a lease was
// lost: the work stops without a terminal status, for redelivery, and is never
// recorded as a user stop.
func LeaseLost(ctx context.Context, err error) bool {
	return errors.Is(context.Cause(ctx), errLeaseLost) || errors.Is(err, errLeaseLost)
}

// hold acquires lock and keeps it renewed until release is called. Renewal
// failures are tolerated until the lease could have expired; then the returned
// context is cancelled with errLeaseLost, so the work under it stops.
func hold(ctx context.Context, lock Lock, ttl, renewEvery time.Duration) (context.Context, func(), error) {
	return holdSplit(ctx, ctx, lock, ttl, renewEvery)
}

exec
/bin/bash -lc "rtk proxy sed -n '130,194p' internal/ingestion/forkrun/enrichment_marker.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
)

// ResolveMarker attempts one due marker under the document's run lease
// (design S6 §3): Queue's outcome decides whether the marker is left, deleted
// or counted, and every write compares the revision read, so a config change
// that lands during the attempt keeps its marker. err is the attempt's
// failure (with MarkerQueued a failed publish, the row sweep publishes the
// row) or a failed marker write.
func (b *EnrichmentBackfill) ResolveMarker(ctx context.Context, m EnrichmentMarker) (string, error) {
	held, release, err := HoldRunLease(ctx, m.DocID, fmt.Sprintf("%s:enrichment-marker:%d", b.Owner, time.Now().UnixNano()))
	if errors.Is(err, ErrLeaseUnavailable) {
		return MarkerLeft, nil
	}
	if err != nil {
		return "", err
	}
	defer release()
	// The attempts are re-read under the lease: the pass's snapshot may predate
	// another ingestor's attempt on the same revision.
	var stored []entity.Task
	if err := b.Rows.DB.WithContext(held).Where("id = ? AND task_type = ? AND chunk_ids = ?", m.ID, EnrichmentBackfillTaskType, m.Revision).
		Limit(1).Find(&stored).Error; err != nil {
		return "", err
	}
	if len(stored) == 0 {
		return MarkerChanged, nil
	}
	attempts := stored[0].RetryCount
	outcome, _, queueErr := b.Queue(held, m.DocID)
	switch {
	case outcome == BackfillQueued:
		return b.dropMarker(held, m, MarkerQueued, queueErr)
	case queueErr == nil && outcome == BackfillWaiting:
		return MarkerLeft, nil
	case queueErr == nil:
		return b.dropMarker(held, m, MarkerCleared, nil)
	case ctx.Err() != nil || LeaseLost(held, queueErr):
		// A shutdown (or a lost lease) is not the document's failure.
		return MarkerLeft, queueErr
	case errors.Is(queueErr, ErrNotAdmitted):
		return b.dropMarker(held, m, MarkerRefused, queueErr)
	case errors.Is(queueErr, ErrLargeSourceBusy):
		// A large run holds the gate (for hours): the marker waits for it and
		// is never exhausted by it.
		return MarkerLeft, nil
	case attempts+1 >= MaxEnrichmentRetries:
		return b.dropMarker(held, m, MarkerExhausted, queueErr)
	}
	result := b.Rows.DB.WithContext(held).Model(&entity.Task{}).Where("id = ? AND chunk_ids = ?", m.ID, m.Revision).
		Updates(map[string]any{"retry_count": attempts + 1, "progress_msg": fmt.Sprintf("attempt %d of %d failed: %v", attempts+1,
			MaxEnrichmentRetries, queueErr)})
	if result.Error != nil {
		return "", result.Error
	}
	if result.RowsAffected == 0 {
		return MarkerChanged, queueErr
	}
	return MarkerRetried, queueErr
}

// dropMarker deletes the marker if it still carries the revision read.
func (b *EnrichmentBackfill) dropMarker(held context.Context, m EnrichmentMarker, outcome string, cause error) (string, error) {
	result := b.Rows.DB.WithContext(held).Where("id = ? AND task_type = ? AND chunk_ids = ?", m.ID, EnrichmentBackfillTaskType, m.Revision).
		Delete(&entity.Task{})
	if result.Error != nil {

exec
/bin/bash -lc "rtk proxy sed -n '895,965p' internal/ingestion/service/ingestion_service.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
// failure paths usually carry an already-cancelled context, and losing the
// FAILED write would turn a settled task into a redelivery loop.
func (e *Ingestor) markFailed(ctx context.Context, taskID, reason string) bool {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
	defer cancel()
	if uErr := e.ingestionTaskSvc.MarkFailed(ctx, taskID, reason); uErr != nil {
		common.Error(fmt.Sprintf("Failed to set task %s to FAILED", taskID), uErr)
		return false
	}
	return true
}

// runTask executes the task's business logic — document pipeline and
// completion — behind the heartbeat. It returns whether the task reached a
// durably-persisted terminal status.
func (e *Ingestor) runTask(ctx context.Context, task *entity.IngestionTask) bool {
	select {
	case <-ctx.Done():
		if e.ctx.Err() != nil || e.dispatchCtx.Err() != nil || forkrun.LeaseLost(ctx, nil) {
			common.Info(fmt.Sprintf("Task %s aborted due to ingestor shutdown, leaving for redelivery", task.ID))
			return false
		}
		common.Info(fmt.Sprintf("Task %s cancelled", task.ID))
		e.markTerminalProgress(task)
		stopped := e.markStopped(context.Background(), task.ID)
		if stopped {
			e.recordTerminalPipelineLog(context.Background(), task, string(entity.TaskStatusCancel), "Task stopped by user.")
		}
		return stopped
	default:
	}

	// Any Redis cancel flag that exists now is stale — a leftover from a previous
	// run whose
	// markStopped failed to delete it. The current run's cancel is signalled
	// by the DB status (STOPPING), which defaultCancelCheck falls back to
	// when the Redis flag is absent. Clearing a stale flag here is safe:
	// a genuine concurrent cancel sets the task to STOPPING in DB.
	if rc := e.deps.KV; rc != nil {
		key := fmt.Sprintf("%s-cancel", task.ID)
		utility.BestEffort(fmt.Sprintf("clear stale cancel flag for %s", task.ID), func() error {
			rc.Delete(ctx, key)
			return nil // Delete returns bool; false may mean "key not found" or "error"
		})
	}

	if err := e.runDocumentTask(ctx, task); err != nil {
		e.clearPendingCompileEvent(task.ID)
		e.clearPendingEnrichment(task.ID)
		if forkrun.LeaseLost(ctx, err) {
			common.Info(fmt.Sprintf("Task %s lost its fork run lease, leaving for redelivery", task.ID))
			return false
		}
		if errors.Is(err, context.Canceled) {
			if e.ctx.Err() != nil || e.dispatchCtx.Err() != nil {
				common.Info(fmt.Sprintf("Task %s pipeline interrupted by ingestor shutdown, leaving for redelivery", task.ID))
				return false
			}
			common.Info(fmt.Sprintf("Task %s cancelled during pipeline", task.ID))
			e.markTerminalProgress(task)
			stopped := e.markStopped(ctx, task.ID)
			if stopped {
				e.recordTerminalPipelineLog(ctx, task, string(entity.TaskStatusCancel), "Task stopped by user.")
			}
			return stopped
		}
		if errors.Is(err, context.DeadlineExceeded) {
			common.Info(fmt.Sprintf("Task %s timed out during pipeline", task.ID))
			e.markTerminalProgress(task)
			ok := e.markFailed(ctx, task.ID, "Task timed out.")
			if ok {

exec
/bin/bash -lc 'rtk bash build.sh --test ./internal/ingestion/forkrun/...' in /home/jo/rf/ragflow_go-excl
2026-11-11T17:38:50.973838Z ERROR codex_app_server::bespoke_event_handling: request failed with client error: JSONRPCErrorError { code: -32000, data: None, message: "command execution approval is not supported in exec mode for thread `01a1cbaf-83a3-7fd0-a9bc-7a8ea9507ee6`" }
 exited 1:
2026-11-11T17:38:50.974398Z ERROR codex_core::tools::router: error=exec_command failed: CreateProcess { message: "Rejected(\"approval request failed\")" }
codex
I found two concrete issues: the manual replay test uses an unqualified constructor from another package, and two new ordering assertions compare events logged after the lock releases, allowing correct execution to fail them.

The package tests stopped before compilation because native dependencies are missing and a resource download failed. Automatic approval review rejected the retry outside the sandbox, so I’ll distinguish static verification from test results in the report.
exec
/bin/bash -lc 'rtk git status --short' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
?? .codegraph/
?? .serena/
exec
/bin/bash -lc "rtk proxy sed -n '1,115p' internal/ingestion/forkrun/lookahead.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
package forkrun

import (
	"context"
	"errors"
	"sync"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// CanonicalLookaheadLease is the lab-wide slotted lock of look-ahead canonical
// calls (P5 range parallelism, p5_range_parallel_design.md v3): a capacity
// budget, not a safety lock. A look-ahead call takes one of
// Runner.LookaheadSlots slots without waiting and holds it around one
// canonical call only (the child and its object writes); the call runs under
// the run's pool context, so a lapsed slot is logged and never ends the call. The order is run lease
// (L24), the large-source gate, then this slot or the vision runtime lease
// and the tenant lock, never both (rebase invariant L26).
const CanonicalLookaheadLease = "fork_canonical_lookahead"

// canonicalFunc runs range i's canonical call (canonicalRange) under ctx.
type canonicalFunc func(ctx context.Context, i int) (*visioncanonical.Result, map[string]any, error)

// lookahead runs a document's canonical calls ahead of its in-order index.
// The window is tied to the index position n, the range the index needs
// next: canonical(n) runs without a slot when the index needs it and no
// look-ahead ran it (it never waits); ranges n+1 … n+K-1 start only with a
// slot taken at once, tried again whenever a canonical call or an index
// finishes. Every call runs under the pool context. The first error that is
// not a cancellation the pool itself caused is the origin: it cancels the
// pool (killing the look-ahead children), every later error is dropped, no
// further index starts (admit) and the run returns the origin. Slot tries run
// outside a.mu, one at a time, so a slow Kvrocks never delays the origin.
// A look-ahead call also needs room in the process's child budget (budget.go),
// taken before its slot; a run entering over the budget cancels it
// (preemption), and the index then reruns the range as the head.
type lookahead struct {
	pool     context.Context
	cancel   context.CancelFunc
	canon    canonicalFunc
	ranges   []visioncanonical.PlanRange
	parallel int
	slots    SlotLock
	count    int
	budget   *ChildBudget
	docID    string
	wg       sync.WaitGroup

	mu      sync.Mutex
	next    int
	started []bool
	calls   []*canonicalCall
	origin  error
	// trying is set while one fill tries slots (outside a.mu between its
	// tries); retry asks it to try again because a call finished meanwhile.
	trying, retry bool
	// What the run-end log reports: look-ahead calls started, tries without a
	// free slot, tries that failed, tries without room in the child budget,
	// look-ahead calls preempted.
	ahead, noSlot, tryErrors, noBudget, preempted int
}

type canonicalCall struct {
	done     chan struct{}
	result   *visioncanonical.Result
	metadata map[string]any
	err      error
	// grant is a look-ahead call's place in the child budget (nil for the
	// head); preempted is set before done when a run's entry cancelled it.
	grant     *budgetCall
	preempted bool
}

// lookahead returns the document's look-ahead, or nil for the sequential run:
// no lock, no child budget, K <= 1 or C == 0, a source under the large-source gate, or a plan
// whose ranges share a page or a start page (their chunk ids, objects and
// compensation can collide).
func (r *Runner) lookahead(ctx context.Context, doc *entity.Document, ranges []visioncanonical.PlanRange, canon canonicalFunc) *lookahead {
	if r.LookaheadLock == nil || r.Children == nil || r.CanonicalParallel <= 1 || r.LookaheadSlots <= 0 || doc.Size > largeSource || overlapping(ranges) {
		return nil
	}
	pool, cancel := context.WithCancel(ctx)
	return &lookahead{pool: pool, cancel: cancel, canon: canon, ranges: ranges, parallel: r.CanonicalParallel,
		slots: SlotLock{Key: CanonicalLookaheadLease, Locks: r.LookaheadLock, TTL: r.LockTTL, RenewEvery: r.LockRenewEvery},
		count: r.LookaheadSlots, budget: r.Children, docID: doc.ID, started: make([]bool, len(ranges)), calls: make([]*canonicalCall, len(ranges))}
}

// overlapping reports whether two ranges share a page (pages (FromPage,
// ToPage]) or a start page, which the fork's chunk ids carry.
func overlapping(ranges []visioncanonical.PlanRange) bool {
	for i, a := range ranges {
		for _, b := range ranges[i+1:] {
			if a.FromPage == b.FromPage || (a.FromPage < b.ToPage && b.FromPage < a.ToPage) {
				return true
			}
		}
	}
	return false
}

// take returns range i's canonical result for the index, starting its call
// when no look-ahead did. A look-ahead call it waits on is adopted: the run's
// own count covers it and no entry preempts it any more; one preempted before
// reruns as the head (no slot, no budget). After an origin error, recorded
// before or while it waited, it returns the origin.
func (a *lookahead) take(i int) (*visioncanonical.Result, map[string]any, error) {
	a.mu.Lock()
	if a.origin != nil {
		defer a.mu.Unlock()
		return nil, nil, a.origin
	}

exec
/bin/bash -lc "rtk rg -n 'NewChildExclusion|ChildExclusion' internal/ingestion/forkrun/vision_replay_manual_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
387:		Exclusion: NewChildExclusion(),

exec
/bin/bash -lc "rtk proxy sed -n '150,312p' internal/ingestion/forkrun/lookahead.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
// admits no further index.
func (a *lookahead) admit() error {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.origin
}

// fill starts the window's ranges that have not started while the child
// budget has room and a slot is free at once; no room or any try error means
// no look-ahead now. It runs without a.mu: one fill at a time is trying
// (trying, under a.mu, until it returns), the budget is asked under a.mu and
// the slot tried outside it, and the range starts only if it is still wanted
// and no entry preempted the grant; a call that finishes during the try makes
// the try go on (retry). Every grant that starts no call leaves the budget.
func (a *lookahead) fill() {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.trying {
		a.retry = true
		return
	}
	a.trying = true
	defer func() { a.trying = false }()
	for {
		j := a.wanted()
		if j < 0 {
			return
		}
		a.retry = false
		ctx, cancel := context.WithCancelCause(a.pool)
		grant, ok := a.budget.tryAhead(cancel)
		if !ok {
			// No room: no look-ahead now. a.mu was held since retry was
			// cleared, so no retry is pending: one ask per trigger.
			cancel(nil)
			a.noBudget++
			return
		}
		drop := func() {
			grant.leave()
			cancel(nil)
		}
		a.mu.Unlock()
		held, release, err := a.slots.Shared(a.pool, a.count)
		a.mu.Lock()
		live := a.origin == nil && a.pool.Err() == nil
		switch {
		case err == nil && live && !a.started[j] && ctx.Err() == nil:
			a.ahead++
			a.start(j, ctx, cancel, grant, held, release)
			continue
		case err == nil && live && !a.started[j]:
			// A run's entry preempted the grant before the call started, or
			// the pool ended after live was read: no child, no look-ahead now.
			if errors.Is(context.Cause(ctx), errPreempted) {
				a.preempted++
			}
			a.mu.Unlock()
			release()
			a.mu.Lock()
			drop()
		case err == nil:
			// Taken by the head meanwhile, or the run failed: not wanted. The
			// fill stays the trying one across the release and goes on with
			// the next wanted range.
			a.mu.Unlock()
			release()
			a.mu.Lock()
			drop()
			continue
		case !live:
			drop()
		case errors.Is(err, ErrLeaseUnavailable):
			drop()
			a.noSlot++
		default:
			drop()
			a.tryErrors++
			common.Warn("fork canonical look-ahead slot try failed", zap.String("doc_id", a.docID), zap.Error(err))
		}
		if !a.retry {
			return
		}
	}
}

// wanted is the lowest range of the window that has not started, or -1 when
// none is or the run failed. a.mu is held.
func (a *lookahead) wanted() int {
	if a.origin != nil || a.pool.Err() != nil {
		return -1
	}
	for j := a.next + 1; j < min(a.next+a.parallel, len(a.ranges)); j++ {
		if !a.started[j] {
			return j
		}
	}
	return -1
}

// start runs range j's canonical call under ctx: the pool for the head, its
// own child of the pool (cancel) for a look-ahead call, which holds its budget
// grant and its slot (held, release) around the call: the child and its object
// writes. A look-ahead call a run's entry cancelled while the pool is live is
// preempted, not an error; any other error is recorded before the slot is
// released. The slot is released and the budget left before done. a.mu is
// held.
func (a *lookahead) start(j int, ctx context.Context, cancel context.CancelCauseFunc, grant *budgetCall, held context.Context, release func()) *canonicalCall {
	call := &canonicalCall{done: make(chan struct{}), grant: grant}
	a.started[j], a.calls[j] = true, call
	a.wg.Add(1)
	go func() {
		defer a.wg.Done()
		call.result, call.metadata, call.err = a.canon(ctx, j)
		// A lapse of the slot itself, not a run that ended (whose lost lease
		// reaches held as the same cause).
		// held is read first: a run's cancellation reaches the pool before held.
		lapsed := release != nil && LeaseLost(held, nil) && a.pool.Err() == nil
		// Only a cancellation whose cause is the entry's, with the pool live; a
		// call that finished before the cancel keeps its result.
		call.preempted = grant != nil && call.err != nil && errors.Is(call.err, context.Canceled) &&
			errors.Is(context.Cause(ctx), errPreempted) && a.pool.Err() == nil
		if call.err != nil && !call.preempted {
			a.fail(rangeError(a.ranges[j], call.err))
		}
		if release != nil {
			if lapsed {
				common.Warn("fork canonical look-ahead slot lapsed during the call", zap.String("doc_id", a.docID),
					zap.Int64("from_page", a.ranges[j].FromPage), zap.Int64("to_page", a.ranges[j].ToPage))
			}
			release()
		}
		if grant != nil {
			grant.leave()
			cancel(nil)
		}
		close(call.done)
		a.fill()
	}()
	return call
}

// fail records err as the origin unless one is recorded, cancels the pool and
// returns the origin.
func (a *lookahead) fail(err error) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.origin == nil {
		a.origin = err
		a.cancel()
	}
	return a.origin
}

// stop cancels the pool and waits until every call returned: every child is
// reaped and every slot released. A nil look-ahead (the sequential run) has
// nothing to stop.
func (a *lookahead) stop() {
	if a == nil {
		return
	}
	a.cancel()
	a.wg.Wait()

exec
/bin/bash -lc "rtk proxy sed -n '35,135p' internal/ingestion/forkrun/budget.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
}

// NewChildBudget returns the process's child budget of limit children.
func NewChildBudget(limit int) *ChildBudget { return &ChildBudget{limit: limit} }

// enter counts a fork run until its leave, which runs once however often it is
// called. Over the budget, the newest look-ahead calls not yet cancelled are
// cancelled (errPreempted) until the run fits or none is left; the run itself
// is never refused or delayed. A nil budget counts nothing.
func (b *ChildBudget) enter() (leave func()) {
	if b == nil {
		return func() {}
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	b.runs++
	for b.runs+b.uncancelled() > b.limit {
		victim := (*budgetCall)(nil)
		for i := len(b.calls) - 1; i >= 0; i-- {
			if !b.calls[i].cancelled {
				victim = b.calls[i]
				break
			}
		}
		if victim == nil {
			break
		}
		victim.cancelled = true
		victim.cancel(errPreempted)
	}
	var once sync.Once
	return func() {
		once.Do(func() {
			b.mu.Lock()
			defer b.mu.Unlock()
			b.runs--
		})
	}
}

// uncancelled is how many calls in flight no entry cancelled. b.mu is held.
func (b *ChildBudget) uncancelled() int {
	n := 0
	for _, call := range b.calls {
		if !call.cancelled {
			n++
		}
	}
	return n
}

// tryAhead grants one look-ahead call, whose context cancel is, when the runs
// and the calls in flight (cancelled ones included) leave room for one more.
func (b *ChildBudget) tryAhead(cancel context.CancelCauseFunc) (*budgetCall, bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.runs+len(b.calls)+1 > b.limit {
		return nil, false
	}
	call := &budgetCall{budget: b, cancel: cancel}
	b.calls = append(b.calls, call)
	return call, true
}

// adopt hands a look-ahead call the index now waits on to its run's count: it
// leaves the list and no entry can cancel it any more. A call already
// cancelled stays counted until it returned.
func (b *ChildBudget) adopt(call *budgetCall) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if !call.cancelled {
		b.remove(call)
	}
}

// leave removes the call from the budget; later leaves do nothing.
func (c *budgetCall) leave() {
	c.budget.mu.Lock()
	defer c.budget.mu.Unlock()
	c.budget.remove(c)
}

// remove takes call out of the list if it is in it. b.mu is held.
func (b *ChildBudget) remove(call *budgetCall) {
	for i, c := range b.calls {
		if c == call {
			b.calls = append(b.calls[:i], b.calls[i+1:]...)
			return
		}
	}
}

exec
/bin/bash -lc "rtk proxy rg -n 'ProcessSidecar\\s*\\{' --glob '*.go'" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
internal/forkeval/abstain/wire.go:123:	process := &forkrun.ProcessSidecar{
internal/forkeval/abstain/wire_test.go:219:func processSidecar(t *testing.T, mode string) *forkrun.ProcessSidecar {
internal/forkeval/abstain/wire_test.go:227:	return &forkrun.ProcessSidecar{Command: visioncanonical.Command{Executable: executable,
internal/ingestion/forkrun/toc_test.go:469:	p := &ProcessSidecar{QdrantURL: "http://qdrant.invalid", HTTPClient: http.DefaultClient, State: noState{}, Tasks: noTasks{}}
internal/ingestion/forkrun/sidecar_test.go:122:	sidecar := &ProcessSidecar{
internal/ingestion/forkrun/sidecar_test.go:222:	sidecar := &ProcessSidecar{
internal/ingestion/forkrun/sidecar_test.go:254:func earlyCheckSidecar(t *testing.T, qdrantURL string, reg *memLocks) *ProcessSidecar {
internal/ingestion/forkrun/sidecar_test.go:256:	return &ProcessSidecar{Exclusion: NewChildExclusion(), QdrantURL: qdrantURL, HTTPClient: http.DefaultClient, Command: visioncanonical.Command{Executable: "/nonexistent/sidecar"},
internal/ingestion/forkrun/sidecar_test.go:551:	sidecar := &ProcessSidecar{
internal/ingestion/forkrun/sidecar_test.go:671:			sidecar := &ProcessSidecar{
internal/ingestion/forkrun/vision_replay_manual_test.go:386:	process := &forkrun.ProcessSidecar{
internal/ingestion/forkrun/plan_manual_test.go:39:	sidecar := &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: python, Args: []string{"-B", dir + "/canonical.py"}, Dir: dir},
internal/ingestion/forkrun/exclusion_entries_test.go:75:func entrySidecar(lock *ChildExclusion, reg *memLocks, command visioncanonical.Command, qdrantURL string) *ProcessSidecar {
internal/ingestion/forkrun/exclusion_entries_test.go:76:	return &ProcessSidecar{Exclusion: lock, Command: command,
internal/ingestion/service/fork_document.go:91:	process := &forkrun.ProcessSidecar{
internal/ingestion/forkrun/enrich_test.go:402:func enrichProcess(t *testing.T, mode string, q http.Handler) *ProcessSidecar {
internal/ingestion/forkrun/enrich_test.go:413:	return &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkEnrichHelperProcess$"},
internal/ingestion/forkrun/record_manual_test.go:209:		sidecar := &recordingSidecar{inner: &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: python,
internal/ingestion/forkrun/lookahead_test.go:650:			runner.Sidecar = processCanonical{fakeSidecar: sidecar, process: &ProcessSidecar{
internal/ingestion/forkrun/lookahead_test.go:690:	p := &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: "/nonexistent", Env: env}, Limits: Limits{Canonical: testLimits()}}
internal/ingestion/forkrun/vision_test.go:610:func leaseSidecar(t *testing.T, reg *memLocks, qdrantURL string, command string, visionWait time.Duration) *ProcessSidecar {
internal/ingestion/forkrun/vision_test.go:612:	return &ProcessSidecar{
internal/ingestion/forkrun/vision_test.go:825:	sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client()}
internal/ingestion/forkrun/vision_test.go:880:		gate := (&ProcessSidecar{QdrantURL: odd.URL, HTTPClient: odd.Client()}).visionSettingsGate
internal/ingestion/forkrun/vision_test.go:894:	sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client(), State: noState{}, Tasks: noTasks{},
internal/ingestion/forkrun/vision_test.go:967:	sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client(), State: noState{}, Tasks: noTasks{},
internal/ingestion/forkrun/visualgraph_test.go:446:	e.sidecar = &ProcessSidecar{
internal/ingestion/forkrun/failure_message_test.go:168:			sidecar := &ProcessSidecar{
internal/ingestion/forkrun/index_slots_test.go:273:			sidecar := &ProcessSidecar{
internal/ingestion/forkrun/abstain_test.go:93:func abstainProcess(t *testing.T, mode string, q http.Handler) *ProcessSidecar {
internal/ingestion/forkrun/abstain_test.go:101:	return &ProcessSidecar{Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkAbstainHelperProcess$"},

exec
/bin/bash -lc "rtk codegraph callers 'ChildExclusion.Exclusive' --limit 100" in /home/jo/rf/ragflow_go-excl
 succeeded in 158ms:

Callers of "ChildExclusion.Exclusive" (11):

method ChildExclusion::Exclusive (go) — internal/ingestion/forkrun/exclusion.go:101
function    TestChildExclusionWaitReturnsALostLease
  internal/ingestion/forkrun/exclusion_test.go:270

function    TestALookaheadBlockedAtSharedReturnsPreempted
  internal/ingestion/forkrun/exclusion_entries_test.go:916

function    TestVisualGraphBlockedAtSharedIsShutdownOrLeaseLost
  internal/ingestion/forkrun/exclusion_entries_test.go:867

function    TestBackfillOfASmallSourceBlockedBehindALargeRunLeavesTheMarkerOnStop
  internal/ingestion/forkrun/exclusion_entries_test.go:823

function    TestChildExclusionOwnerTokenPasses
  internal/ingestion/forkrun/exclusion_test.go:208

function    takeExclusive
  internal/ingestion/forkrun/exclusion_test.go:61

function    TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext
  internal/ingestion/forkrun/exclusion_entries_test.go:703

function    TestARunStoppedWhileItsLookaheadIsBlockedReturns
  internal/ingestion/forkrun/exclusion_entries_test.go:963

function    TestChildExclusionWaitReturnsTheContextError
  internal/ingestion/forkrun/exclusion_test.go:240

function    TestEntriesTakeSharedBeforeTheirLeases
  internal/ingestion/forkrun/exclusion_entries_test.go:451

method      updateForkDatasetVision
  internal/service/dataset/fork_vision_settings.go:255


exec
/bin/bash -lc "rtk codegraph callers 'newForkRunner' --limit 100" in /home/jo/rf/ragflow_go-excl
 succeeded in 149ms:

Callers of "newForkRunner" (2):

function newForkRunner (go) — internal/ingestion/service/fork_document.go:54
function    TestForkRunnerRefusesMoreLookaheadSlotsThanTheLockHas
  internal/ingestion/service/fork_lookahead_config_test.go:28

method      forkRunner
  internal/ingestion/service/fork_document.go:49


exec
/bin/bash -lc 'rtk codegraph callers --help' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
Usage: codegraph callers [options] <symbol>

Find all functions/methods that call a specific symbol

Options:
  -p, --path <path>     Project path
  -f, --file <path>     Narrow definitions by file path or suffix (no match:
                        show all with a note)
  -l, --limit <number>  Maximum results per definition (also caps the JSON
                        union) (default: "20")
  -j, --json            Output as JSON
  -h, --help            display help for command

exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.Enrich' --limit 100" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.Index' --limit 100" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.Canonical' --limit 100" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.VisualGraph' --limit 100" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callers 'ProcessSidecar.Plan' --limit 100" in /home/jo/rf/ragflow_go-excl
 succeeded in 216ms:

Callers of "ProcessSidecar.VisualGraph" (3):

method ProcessSidecar::VisualGraph (go) — internal/ingestion/forkrun/visualgraph.go:163
function    TestVisualGraphSidecarStartFailureIsFailed
  internal/ingestion/forkrun/visualgraph_test.go:1175

method      VisualGraph
  internal/ingestion/service/fork_visual_graph.go:30

method      run
  internal/ingestion/forkrun/visualgraph_test.go:511


 succeeded in 217ms:

Callers of "ProcessSidecar.Plan" (10):

method ProcessSidecar::Plan (go) — internal/ingestion/forkrun/sidecar.go:170
function    TestAnOrdinaryChildWaitsForTheLargeRun
  internal/ingestion/forkrun/exclusion_entries_test.go:610

function    TestManualPlanThroughTheRealSidecar
  internal/ingestion/forkrun/plan_manual_test.go:48

function    TestEntriesHoldSharedAroundTheChild
  internal/ingestion/forkrun/exclusion_entries_test.go:330

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:271

function    TestTheLargeRunWaitsForAnInFlightChild
  internal/ingestion/forkrun/exclusion_entries_test.go:662

method      Plan
  internal/ingestion/forkrun/enrichment.go:704

method      Plan
  internal/ingestion/forkrun/runner.go:49

method      Plan
  internal/ingestion/forkrun/record_manual_test.go:60

method      Plan
  internal/ingestion/forkrun/vision_replay_manual_test.go:119

method      Plan
  internal/ingestion/forkrun/exclusion_entries_test.go:140


 succeeded in 228ms:

Callers of "ProcessSidecar.Index" (29):

method ProcessSidecar::Index (go) — internal/ingestion/forkrun/sidecar.go:204
function    TestIndexFencesASettingsChange
  internal/ingestion/forkrun/settings_fence_test.go:57

function    TestIndexHoldsTheTenantLockByReadiness
  internal/ingestion/forkrun/index_slots_test.go:134

function    TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun
  internal/ingestion/forkrun/exclusion_entries_test.go:507

function    TestIndexServesSettingsBackendFailuresAsFailures
  internal/ingestion/forkrun/sidecar_test.go:490

function    TestIndexBackendFailureKeepsTheForksMessage
  internal/ingestion/forkrun/failure_message_test.go:232

function    TestIndexEscalatesWhenTheCollectionStopsBeingReady
  internal/ingestion/forkrun/index_slots_test.go:163

function    TestIndexReportsAMismatchAfterAGenerationChangeAsSuch
  internal/ingestion/forkrun/settings_fence_test.go:133

function    TestIndexReturnsTheGatewayCacheRefusals
  internal/ingestion/forkrun/sidecar_test.go:565

function    TestVisionLeaseOrderIsRunVisionTenant
  internal/ingestion/forkrun/vision_test.go:639, 651

function    TestIndexSettingsVerdictsAreRefusals
  internal/ingestion/forkrun/sidecar_test.go:426

function    TestEntriesHoldSharedAroundTheChild
  internal/ingestion/forkrun/exclusion_entries_test.go:332

function    TestIndexFencesAStaleVisionRange
  internal/ingestion/forkrun/settings_fence_test.go:107

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:278

function    runIndexUntilCancelled
  internal/ingestion/forkrun/sidecar_test.go:148

function    TestVisionSlotsAdmitConcurrentRanges
  internal/ingestion/forkrun/index_slots_test.go:320, 327

function    TestProcessSidecarWiresTheLLMCacheRoute
  internal/ingestion/forkrun/toc_test.go:516, 519

function    TestIndexRefusesWhatItCannotRunSafely
  internal/ingestion/forkrun/vision_test.go:770, 775

function    TestIndexCompensatesAMessageBearingFailure
  internal/ingestion/forkrun/failure_message_test.go:179

function    TestLostVisionLeaseStopsTheRange
  internal/ingestion/forkrun/vision_test.go:680

function    TestIndexNamesTheGatewayRefusal
  internal/ingestion/forkrun/sidecar_test.go:233

function    TestSharedIndexAnswersTheEnsureFromTheLiveIndex
  internal/ingestion/forkrun/index_slots_test.go:284

function    TestSharedIndexRefusesTheVisionCreateBeforeTheRecord
  internal/ingestion/forkrun/index_slots_test.go:192

function    TestEntriesTakeSharedBeforeTheirLeases
  internal/ingestion/forkrun/exclusion_entries_test.go:439

function    earlyCheckIndex
  internal/ingestion/forkrun/sidecar_test.go:264

function    TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint
  internal/ingestion/forkrun/sidecar_test.go:681

function    TestVisionRuntimeExcludesTwoTenants
  internal/ingestion/forkrun/vision_test.go:719, 727, 744

method      Index
  internal/ingestion/forkrun/vision_replay_manual_test.go:206

method      Index
  internal/ingestion/forkrun/runner.go:51

method      Index
  internal/ingestion/forkrun/exclusion_entries_test.go:164


 succeeded in 239ms:

Callers of "ProcessSidecar.Enrich" (10):

method ProcessSidecar::Enrich (go) — internal/ingestion/forkrun/enrich.go:237
function    TestProcessSidecarEnrichAdmitsAnExistingVisionCollection
  internal/ingestion/forkrun/enrich_test.go:481, 488

function    TestEnrichHoldsTheTenantLockExclusive
  internal/ingestion/forkrun/slot_lock_test.go:307

function    TestProcessSidecarEnrichFencesTheSettings
  internal/ingestion/forkrun/enrich_test.go:509

function    TestEntriesHoldSharedAroundTheChild
  internal/ingestion/forkrun/exclusion_entries_test.go:336

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:283

function    TestProcessSidecarEnrichAdmitsTheWholeInventory
  internal/ingestion/forkrun/enrich_test.go:526

function    TestProcessSidecarEnrichRefusesTheCheckpoint
  internal/ingestion/forkrun/enrich_test.go:461

function    TestProcessSidecarEnrichCallsWithoutCompensation
  internal/ingestion/forkrun/enrich_test.go:443

function    TestEntriesTakeSharedBeforeTheirLeases
  internal/ingestion/forkrun/exclusion_entries_test.go:443

method      Enrich
  internal/ingestion/forkrun/enrich.go:30


 succeeded in 245ms:

Callers of "ProcessSidecar.Canonical" (8):

method ProcessSidecar::Canonical (go) — internal/ingestion/forkrun/sidecar.go:186
function    TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand
  internal/ingestion/forkrun/lookahead_test.go:691

function    TestALookaheadBlockedAtSharedReturnsPreempted
  internal/ingestion/forkrun/exclusion_entries_test.go:928

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:274

function    TestARunStoppedWhileItsLookaheadIsBlockedReturns
  internal/ingestion/forkrun/exclusion_entries_test.go:976

method      Canonical
  internal/ingestion/forkrun/lookahead_test.go:630

method      Canonical
  internal/ingestion/forkrun/record_manual_test.go:64

method      Canonical
  internal/ingestion/forkrun/exclusion_entries_test.go:156

method      Canonical
  internal/ingestion/forkrun/runner.go:50


exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.Plan' --limit 100" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.VisualGraph' --limit 100" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.Index' --limit 100" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.Enrich' --limit 100" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk codegraph callees 'ProcessSidecar.Canonical' --limit 100" in /home/jo/rf/ragflow_go-excl
 succeeded in 221ms:

Callees of "ProcessSidecar.Plan" (4):

method ProcessSidecar::Plan (go) — internal/ingestion/forkrun/sidecar.go:170
function    CallPlan
  internal/visioncanonical/plan.go:117

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

struct      PlanResult [references]
  internal/visioncanonical/plan.go:86

struct      PlanRequest [references]
  internal/visioncanonical/plan.go:20


 succeeded in 222ms:

Callees of "ProcessSidecar.VisualGraph" (40):

method ProcessSidecar::VisualGraph (go) — internal/ingestion/forkrun/visualgraph.go:163
function    Warn
  internal/common/logger.go:314

function    visualGraphFailure
  internal/ingestion/forkrun/visualgraph.go:297

function    TenantCollection
  internal/ingestion/forkrun/sidecar.go:110

function    New
  internal/ingestion/forkindex/gateway.go:273

function    CallVisualGraph
  internal/visioncanonical/visualgraph.go:154

function    visualGraphServer
  internal/ingestion/forkrun/visualgraph.go:290

function    checkSettingsGeneration
  internal/ingestion/forkrun/sidecar.go:415

function    LeaseLost
  internal/ingestion/forkrun/lease.go:60

method      Superseded
  internal/ingestion/forkindex/visualgraph.go:212

method      lost
  internal/ingestion/forkrun/visualgraph.go:420

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

method      releaseHold
  internal/ingestion/forkrun/visualgraph.go:427

method      alive [references]
  internal/ingestion/forkrun/visualgraph.go:408

method      refusal
  internal/ingestion/forkrun/visualgraph.go:399

method      WipeVisualGraph
  internal/ingestion/forkrun/visualgraph.go:147

method      tenantLock
  internal/ingestion/forkrun/sidecar.go:349

method      BackendFailure
  internal/ingestion/forkindex/gateway.go:575

method      Stop
  internal/ingestion/forkindex/gateway.go:359

method      Refusal
  internal/ingestion/forkindex/gateway.go:468

method      Mutated
  internal/ingestion/forkindex/visualgraph.go:208

struct      Attempt [instantiates]
  internal/ingestion/forkindex/gateway.go:100

struct      VisualGraphAttempt [instantiates]
  internal/ingestion/forkindex/visualgraph.go:48

struct      vgFence [instantiates]
  internal/ingestion/forkrun/visualgraph.go:443

struct      IndexAttempt [instantiates]
  internal/ingestion/forkrun/runner.go:56

struct      VisualGraphTask [instantiates]
  internal/visioncanonical/visualgraph.go:43

struct      vgLease [instantiates]
  internal/ingestion/forkrun/visualgraph.go:324

struct      VisualGraphScope [instantiates]
  internal/visioncanonical/visualgraph.go:35

struct      VisualGraphRun [instantiates, references]
  internal/ingestion/forkrun/visualgraph.go:134

struct      VisualGraphRequest [instantiates]
  internal/visioncanonical/visualgraph.go:55

struct      visualGraphCheckpoint [instantiates]
  internal/ingestion/forkrun/visualgraph.go:499

constant    VisualGraphLeaseLost [references]
  internal/ingestion/forkrun/visualgraph.go:46

constant    VisualGraphContended [references]
  internal/ingestion/forkrun/visualgraph.go:41

constant    VisualGraphSuperseded [references]
  internal/ingestion/forkrun/visualgraph.go:38

constant    VisualGraphShutdown [references]
  internal/ingestion/forkrun/visualgraph.go:49

constant    VisualGraphSuccess [references]
  internal/ingestion/forkrun/visualgraph.go:33

constant    VisualGraphFailed [references]
  internal/ingestion/forkrun/visualgraph.go:43

method      acquire [references]
  internal/ingestion/forkrun/visualgraph.go:343

method      run [references]
  internal/ingestion/forkrun/visualgraph.go:450

struct      VisualGraphInput [references]
  internal/ingestion/forkrun/visualgraph.go:77

variable    errVisualGraphContended [references]
  internal/ingestion/forkrun/visualgraph.go:59


 succeeded in 211ms:

Callees of "ProcessSidecar.Enrich" (25):

method ProcessSidecar::Enrich (go) — internal/ingestion/forkrun/enrich.go:237
function    CallEnrich
  internal/visioncanonical/enrich.go:124

function    NewClient
  internal/engine/qdrant/connector.go:60

function    Warn
  internal/common/logger.go:314

function    documentPointIDs
  internal/ingestion/forkrun/enrich.go:342

function    New
  internal/ingestion/forkindex/gateway.go:273

function    checkSettingsGeneration
  internal/ingestion/forkrun/sidecar.go:415

function    leaseError
  internal/ingestion/forkrun/sidecar.go:594

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

method      visionSettingsGate
  internal/ingestion/forkrun/sidecar.go:507

method      Exclusive
  internal/ingestion/forkrun/slot_lock.go:111

method      tenantLock
  internal/ingestion/forkrun/sidecar.go:349

method      BackendFailure
  internal/ingestion/forkindex/gateway.go:575

method      Stop
  internal/ingestion/forkindex/gateway.go:359

method      Refusal
  internal/ingestion/forkindex/gateway.go:468

method      CollectionExists
  internal/engine/qdrant/vision.go:38

method      Stamp
  internal/ingestion/forkindex/enrichment.go:176

struct      Scope [instantiates]
  internal/engine/qdrant/storage.go:14

struct      EnrichmentAttempt [instantiates]
  internal/ingestion/forkindex/enrichment.go:34

struct      Attempt [instantiates]
  internal/ingestion/forkindex/gateway.go:100

struct      VisionAttempt [instantiates]
  internal/ingestion/forkrun/runner.go:94

struct      enrichmentCheckpoint [instantiates]
  internal/ingestion/forkrun/enrich.go:218

struct      IndexAttempt [instantiates]
  internal/ingestion/forkrun/runner.go:56

struct      EnrichCall [instantiates, references]
  internal/ingestion/forkrun/enrich.go:65

struct      EnrichAttempt [references]
  internal/ingestion/forkrun/enrich.go:37

struct      EnrichRequest [references]
  internal/visioncanonical/enrich.go:35


 succeeded in 230ms:

Callees of "ProcessSidecar.Index" (26):

method ProcessSidecar::Index (go) — internal/ingestion/forkrun/sidecar.go:204
function    checkTOCResult
  internal/ingestion/forkrun/sidecar.go:437

function    Warn
  internal/common/logger.go:314

function    checkSettingsGeneration
  internal/ingestion/forkrun/sidecar.go:415

function    LeaseLost
  internal/ingestion/forkrun/lease.go:60

function    leaseError
  internal/ingestion/forkrun/sidecar.go:594

function    CallIndex
  internal/visioncanonical/index.go:182

method      CacheRefusals
  internal/ingestion/forkindex/llmcache.go:124

method      AdmittedTOCID
  internal/ingestion/forkindex/toc.go:282

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

method      newGateway
  internal/ingestion/forkrun/sidecar.go:466

method      holdTenant
  internal/ingestion/forkrun/sidecar.go:360

method      Compensate
  internal/ingestion/forkindex/state.go:252

method      earlySettingsCheck
  internal/ingestion/forkrun/sidecar.go:551

method      BackendFailure
  internal/ingestion/forkindex/gateway.go:575

method      Stop
  internal/ingestion/forkindex/gateway.go:359

method      SharedRefusal
  internal/ingestion/forkindex/gateway.go:484

method      Refusal
  internal/ingestion/forkindex/gateway.go:468

method      Shared
  internal/ingestion/forkrun/slot_lock.go:52

struct      SlotLock [instantiates]
  internal/ingestion/forkrun/slot_lock.go:38

constant    VisionRuntimeLease [references]
  internal/ingestion/forkrun/sidecar.go:80

constant    VisionWait [references]
  internal/ingestion/forkrun/sidecar.go:87

struct      IndexResult [references]
  internal/visioncanonical/index.go:149

struct      IndexAttempt [references]
  internal/ingestion/forkrun/runner.go:56

struct      IndexRequest [references]
  internal/visioncanonical/index.go:89

variable    ErrSettingsChanged [references]
  internal/ingestion/forkrun/sidecar.go:129

variable    ErrVisionRuntimeBusy [references]
  internal/ingestion/forkrun/sidecar.go:91


 succeeded in 212ms:

Callees of "ProcessSidecar.Canonical" (5):

method ProcessSidecar::Canonical (go) — internal/ingestion/forkrun/sidecar.go:186
function    Call
  internal/visioncanonical/caller.go:31

method      Shared
  internal/ingestion/forkrun/exclusion.go:59

constant    CanonicalWorkdirEnv [references]
  internal/ingestion/forkrun/sidecar.go:181

struct      Expected [references]
  internal/visioncanonical/transport.go:91

struct      Result [references]
  internal/visioncanonical/transport.go:67


exec
/bin/bash -lc "rtk codegraph impact 'Runner.Run' --file internal/ingestion/forkrun/runner.go --limit 100" in /home/jo/rf/ragflow_go-excl
 exited 1 in 0ms:
error: unknown option '--limit'

exec
/bin/bash -lc "rtk proxy rg -n '"'^func Test'"' internal/ingestion/forkrun/exclusion_test.go internal/ingestion/forkrun/exclusion_entries_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
internal/ingestion/forkrun/exclusion_entries_test.go:36:func TestForkExclusionHelperProcess(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:266:func TestEntriesRefuseWithoutTheChildExclusion(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:321:func TestEntriesHoldSharedAroundTheChild(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:372:func TestCanonicalHoldsSharedAroundTheChild(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:398:func TestVisualGraphHoldsSharedAroundTheChild(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:425:func TestEntriesTakeSharedBeforeTheirLeases(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:492:func TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:537:func TestRunHoldsExclusiveInsideTheGateAroundALargeSource(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:564:func TestTheLargeRunsOwnChildrenPassUnderItsExclusive(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:592:func TestAnOrdinaryChildWaitsForTheLargeRun(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:649:func TestTheLargeRunWaitsForAnInFlightChild(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:695:func TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:731:func TestALargeRunBlockedAtExclusiveEndsWithItsContext(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:782:func TestBackfillPlansALargeSourceUnderSharedOnly(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:818:func TestBackfillOfASmallSourceBlockedBehindALargeRunLeavesTheMarkerOnStop(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:861:func TestVisualGraphBlockedAtSharedIsShutdownOrLeaseLost(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:913:func TestALookaheadBlockedAtSharedReturnsPreempted(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:961:func TestARunStoppedWhileItsLookaheadIsBlockedReturns(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:1005:func TestTwoLargeRunsSerializeAtTheGate(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:91:func TestChildExclusionSharedHoldersOverlap(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:111:func TestChildExclusionExclusiveWaitsForEveryHolder(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:150:func TestChildExclusionPendingExclusiveBlocksNewSharedTakes(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:180:func TestChildExclusionCancelledPendingExclusiveClearsThePreference(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:206:func TestChildExclusionOwnerTokenPasses(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:236:func TestChildExclusionWaitReturnsTheContextError(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:267:func TestChildExclusionWaitReturnsALostLease(t *testing.T) {

exec
/bin/bash -lc "rtk proxy sed -n '468,524p' internal/ingestion/forkrun/toc_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func TestProcessSidecarWiresTheLLMCacheRoute(t *testing.T) {
	p := &ProcessSidecar{QdrantURL: "http://qdrant.invalid", HTTPClient: http.DefaultClient, State: noState{}, Tasks: noTasks{}}
	cache := newMemLLMCache()
	attempt := IndexAttempt{CurrentGeneration: noSettingsChange, Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
		Chunks: []json.RawMessage{json.RawMessage(`{"id":"89ec5e71634ee480"}`)},
		Chat:   &ChatAttempt{Model: forkindex.ChatModel{Name: "chat-model", Mode: "cloud", InputLimit: maxIndexRequest}, Get: cache.Get, Set: cache.Set}}
	gateway, err := p.newGateway(attempt, func() bool { return false })
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(gateway)
	defer server.Close()
	frame := func(parts ...string) io.Reader {
		var out bytes.Buffer
		for _, part := range parts {
			var size [4]byte
			binary.BigEndian.PutUint32(size[:], uint32(len(part)))
			out.Write(size[:])
			out.WriteString(part)
		}
		return &out
	}
	for _, step := range []struct {
		method string
		parts  []string
	}{{http.MethodGet, []string{"chat-model", "s", "u", "{}"}}, {http.MethodPut, []string{"chat-model", "s", "u", "{}", "answer"}}} {
		req, _ := http.NewRequest(step.method, server.URL+"/llm_cache", frame(step.parts...))
		resp, err := server.Client().Do(req)
		if err != nil || resp.StatusCode != 200 {
			t.Fatalf("%s: %v %v", step.method, resp, err)
		}
		resp.Body.Close()
	}
	key := "forkllm:cloud:" + forkindex.LLMCacheKey("chat-model", "s", "u", "{}")
	if cache.values[key] != "answer" || cache.ttl[key] != forkindex.LLMCacheTTL {
		t.Fatalf("cache = %v, ttl = %v", cache.values, cache.ttl)
	}
	// An attempt without a chat model has no route.
	attempt.Chat = nil
	gateway, err = p.newGateway(attempt, func() bool { return false })
	if err != nil {
		t.Fatal(err)
	}
	if gateway.LLMCacheGet != nil || gateway.LLMCacheSet != nil {
		t.Fatal("an attempt without a chat model got cache callbacks")
	}
	// The request and the attempt disagree.
	chat := &visioncanonical.ChatModelConfig{}
	if _, err := p.Index(context.Background(), visioncanonical.IndexRequest{ChatModelConfig: chat}, IndexAttempt{}); err == nil {
		t.Fatal("a request with a chat model and an attempt without one was admitted")
	}
	if _, err := p.Index(context.Background(), visioncanonical.IndexRequest{}, IndexAttempt{Chat: &ChatAttempt{}}); err == nil {
		t.Fatal("an attempt with a chat model and a request without one was admitted")
	}
}

exec
/bin/bash -lc "rtk proxy sed -n '110,170p' internal/ingestion/forkrun/vision_replay_manual_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	dir      string
	taskDiff map[string]any
	t        *testing.T
}

func (s *replaySidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	if request.Source.SHA256 != s.rec.Source.SHA256 {
		return nil, fmt.Errorf("lab source sha256 %s differs from the oracle's %s", request.Source.SHA256, s.rec.Source.SHA256)
	}
	plan, err := s.inner.Plan(ctx, request)
	if err != nil {
		return nil, err
	}
	if len(plan.Ranges) != len(s.rec.Ranges) {
		return nil, fmt.Errorf("lab plan has %d ranges, the recording %d: set the document's pages to the recorded range", len(plan.Ranges), len(s.rec.Ranges))
	}
	for i, rng := range plan.Ranges {
		recorded := s.rec.Ranges[i]
		if rng.FromPage != recorded.FromPage || rng.ToPage != recorded.ToPage {
			return nil, fmt.Errorf("lab range %d is (%d,%d], the recording's (%d,%d]", i, rng.FromPage, rng.ToPage, recorded.FromPage, recorded.ToPage)
		}
		if want := ledgerID(s.rec.RunIdentity.IngestionTaskID, s.rec.RunIdentity.Generation, i, rng.FromPage, rng.ToPage); want != recorded.TaskID {
			return nil, fmt.Errorf("range %d: the ledger id %s would not equal the oracle's task id %s", i, want, recorded.TaskID)
		}
	}
	// The plan must agree with the recording on the optional steps: a vision step exactly when the oracle stored
	// vision objects, a TOC step exactly when the oracle's document asked for toc_extraction on a naive parser.
	recordedVision := false
	for _, recorded := range s.rec.Ranges {
		recordedVision = recordedVision || len(recorded.VisionObjects) > 0
	}
	if plan.Vision != recordedVision {
		return nil, fmt.Errorf("lab plan vision step = %v, the recording's vision objects say %v", plan.Vision, recordedVision)
	}
	wantTOC, _ := s.rec.DocParserConfig["toc_extraction"].(bool)
	if plan.TOC != wantTOC {
		return nil, fmt.Errorf("lab plan toc = %v, the oracle's toc_extraction is %v", plan.TOC, wantTOC)
	}
	return plan, nil
}

func (s *replaySidecar) Canonical(_ context.Context, request []byte, expected visioncanonical.Expected, _ string) (*visioncanonical.Result, error) {
	var envelope struct {
		Task json.RawMessage `json:"task"`
	}
	if err := json.Unmarshal(request, &envelope); err != nil {
		return nil, err
	}
	var task map[string]any
	if err := json.Unmarshal(envelope.Task, &task); err != nil {
		return nil, err
	}
	var recorded *replayRange
	for i := range s.rec.Ranges {
		if s.rec.Ranges[i].TaskID == task["id"] {
			recorded = &s.rec.Ranges[i]
		}
	}
	if recorded == nil {
		return nil, fmt.Errorf("no recorded range for the lab's fork task %v", task["id"])
	}

exec
/bin/bash -lc "rtk proxy sed -n '780,827p' internal/ingestion/forkrun/enrichment.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return "", "", errors.New("fork profile: dataset has no fork profile")
	}
	// The gate is tried once: a marker waits for the next pass instead of
	// holding the pass, and is never counted for it (ResolveMarker).
	gated, release, err := holdLargeSource(held, in.Doc, b.LargeSourceLock, 0, b.LockTTL, b.LockRenewEvery)
	if errors.Is(err, errNoLargeSourceGate) {
		common.Warn("fork enrichment backfill: no large-source gate is configured; the marker waits", zap.String("doc_id", docID))
		return "", "", fmt.Errorf("%w (%v)", ErrLargeSourceBusy, err)
	}
	if err != nil {
		return "", "", err
	}
	defer release()
	// A lost gate ends a call with a bare context.Canceled: report it as lost.
	outcome, id, err := b.queueSource(gated, docID, in, parse, profile)
	return outcome, id, leaseError(gated, err)
}

// queueSource is Queue after the gate: it reads the source, plans and queues.
func (b *EnrichmentBackfill) queueSource(held context.Context, docID string, in Input, parse *entity.IngestionTask,
	profile *entity.ForkDatasetProfile) (BackfillOutcome, string, error) {
	source, err := b.Store.SourceBytes(held, in.Doc)
	if err != nil {
		return "", "", fmt.Errorf("fork profile: read source: %w", err)
	}
	if in.Doc.Size != int64(len(source)) {
		return "", "", fmt.Errorf("fork profile: document size %d differs from the stored source (%d bytes)", in.Doc.Size, len(source))
	}
	sum := sha256.Sum256(source)
	src := visioncanonical.Source{Name: docName(in.Doc), SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(source)}
	docConfig, err := b.Store.DocumentConfig(held, docID)
	if err != nil {
		return "", "", fmt.Errorf("fork profile: document config: %w", err)
	}
	parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: docID, Generation: parseGeneration(parse)}
	plan, err := b.Planner.Plan(held, planRequest(in, scope, src, parserConfig, kbParserConfig))
	if err != nil {
		return "", "", fmt.Errorf("fork profile: plan: %w", err)
	}
	if len(plan.Refused) > 0 {
		return "", "", fmt.Errorf("%w: %s", ErrNotAdmitted, strings.Join(plan.Refused, ", "))
	}
	if !plan.Enrichment.Enabled {
		return BackfillDisabled, "", nil
	}

exec
/bin/bash -lc "rtk proxy sed -n '250,280p' internal/ingestion/service/fork_enrichment.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func (e *Ingestor) sweepForkEnrichmentMarkers(db *gorm.DB) {
	rows := forkrun.EnrichmentRows{DB: db}
	runner, err := e.forkRunner()
	if err != nil {
		// Without a fork runner no marker can be planned: warn only when some wait.
		if waiting, _, listErr := rows.DueMarkers(e.ctx, ""); listErr == nil && len(waiting) > 0 {
			common.Warn(fmt.Sprintf("fork enrichment markers: %v", err))
		}
		return
	}
	markers, next, err := rows.DueMarkers(e.ctx, e.enrichmentMarkerCursor)
	if err != nil {
		if !errors.Is(err, context.Canceled) {
			common.Warn(fmt.Sprintf("fork enrichment markers: %v", err))
		}
		return
	}
	e.enrichmentMarkerCursor = next
	backfill := &forkrun.EnrichmentBackfill{Planner: runner.Sidecar, Store: runner.Store, Rows: rows, Publisher: e.enrichmentPublisher, Owner: e.id,
		LargeSourceLock: runner.LargeSourceLock, LockTTL: runner.LockTTL, LockRenewEvery: runner.LockRenewEvery}
	for _, m := range markers {
		if e.ctx.Err() != nil {
			return
		}
		outcome, err := backfill.ResolveMarker(e.ctx, m)
		switch {
		case outcome == forkrun.MarkerRefused:
			common.Warn("fork enrichment backfill refused by the plan; the document is not enriched until another config change",
				zap.String("doc_id", m.DocID), zap.Error(err))
		case outcome == forkrun.MarkerExhausted:
			common.Warn("fork enrichment backfill attempts exhausted; the document is not enriched until a re-parse or another config change",

exec
/bin/bash -lc "rtk proxy sed -n '20,38p' internal/ingestion/service/fork_visual_graph.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
// The fork-profile visual-graph sweep (VG design §1, unit plan U11): its own
// goroutine and ticker in the ingestor, started only when
// ingestor.visual_graph_sweep is on. A pass walks the datasets with a fork
// profile from a keyset cursor and runs at most one build at a time; the
// purge, enrichment and marker sweeps run in their own goroutines and are
// never blocked by a build.

// visualGraphBuilder runs one armed dataset build under the build lease's
// context; *forkrun.ProcessSidecar implements it (unit plan U10).
type visualGraphBuilder interface {
	VisualGraph(ctx context.Context, in forkrun.VisualGraphInput) (forkrun.VisualGraphRun, error)
}

// visualGraphWiper is the engine's visual-graph wipe; *qdrant.DocEngine
// implements it.
type visualGraphWiper interface {
	WipeVisualGraph(ctx context.Context, index, kbID string) error
}


exec
/bin/bash -lc "rtk proxy sed -n '420,455p' internal/ingestion/service/fork_visual_graph.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	kbID := kb.ID
	var (
		ended string
		err   error
	)
	switch run.Outcome {
	case forkrun.VisualGraphLeaseLost:
		common.Warn("fork visual-graph build lost its lease; no end is written, the next arm counts it", zap.String("kb_id", kbID))
		return ""
	case forkrun.VisualGraphSuccess:
		ctx, cancel := context.WithTimeout(context.WithoutCancel(held), visualGraphPublishTimeout)
		defer cancel()
		ended, err = s.publish(ctx, kbID, owner)
	default:
		want, progress := dao.VisualGraphEndedFailed, -1.0
		switch run.Outcome {
		case forkrun.VisualGraphSuperseded:
			want = dao.VisualGraphEndedSuperseded
		case forkrun.VisualGraphContended:
			want = dao.VisualGraphEndedContended
		case forkrun.VisualGraphShutdown:
			want = dao.VisualGraphEndedShutdown
		}
		ctx, cancel := context.WithTimeout(context.WithoutCancel(held), visualGraphEndTimeout)
		defer cancel()
		err = s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			var err error
			ended, err = dao.EndBuild(ctx, tx, kbID, owner, want, progress)
			return err
		})
	}
	switch {
	case errors.Is(err, dao.ErrBuildRowChanged):
		common.Warn("fork visual-graph build row changed before its end was written (re-armed or deleted)", zap.String("kb_id", kbID),
			zap.String("outcome", string(run.Outcome)))
		return ""

exec
/bin/bash -lc "rtk codegraph impact 'Runner.Run' --file internal/ingestion/forkrun/runner.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 162ms:

Impact of changing "Runner.Run" — 53 affected symbols:

method Runner::Run (go) — internal/ingestion/forkrun/runner.go:259
internal/ingestion/forkrun/runner.go
  method      Run:259

internal/ingestion/forkrun/large_source_test.go
  function    TestRunnerStopOrLostLeaseDuringTheGateWait:191
  function    TestRunnerReadsASmallSourceWithoutTheGate:112
  function    TestRunnerHoldsTheGateAroundALargeSource:125
  function    TestRunnerWaitsForTheGateThenProceeds:149
  function    TestRunnerGateTimeoutIsBusyWithoutAWrite:170
  function    TestRunnerLostGateIsALostLeaseNotAStop:221
  function    TestRunnerRefusesALargeSourceWithoutAGate:253

internal/ingestion/forkrun/runner_test.go
  function    TestRunnerRefusesACustomPipelineFirst:633
  function    TestRunnerPurgesAPriorRunOnlyAfterAdmission:544
  function    TestRunnerReportsSkippedRegionImages:773
  function    TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger:616
  function    TestRunnerFinishesAnOpenPurge:593

internal/ingestion/forkrun/vision_test.go
  function    TestRunnerAdmitsTheNonPDFSentinelForVision:109
  function    TestRunnerVisionRangesCarryTheVisionInputs:50
  function    TestRunnerRefusesVisionBeforeTheLedger:201
  function    TestRunnerNonVisionRangeCarriesNoVisionFields:181
  function    TestVisionIndexRequestIsWhatTheSidecarReads:148

internal/ingestion/forkrun/budget_test.go
  function    TestAFailedRerunIsTheOrigin:679
  function    TestEveryRunEntersTheChildBudget:784
  function    TestAnIndependentErrorRacingAPreemptIsTheOrigin:705
  function    TestAnAdoptedLookaheadIsNeverPreempted:728
  function    TestAPreemptedLookaheadRerunsAsTheHead:442
  function    TestARunLeavesTheBudgetAfterItsLookaheadIsReaped:810
  function    TestAPreemptionAtTheObjectWritesReruns:488
  function    TestACallFinishedBeforeThePreemptKeepsItsResult:523

internal/ingestion/forkrun/exclusion_entries_test.go
  function    TestALookaheadBlockedAtSharedReturnsPreempted:913
  function    TestRunHoldsExclusiveInsideTheGateAroundALargeSource:537
  function    TestEntriesRefuseWithoutTheChildExclusion:266
  function    runAsync:222
  function    TestTwoLargeRunsSerializeAtTheGate:1005
  function    TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun:492
  function    TestCanonicalHoldsSharedAroundTheChild:372
  function    TestALargeRunBlockedAtExclusiveEndsWithItsContext:731
  function    TestAnOrdinaryChildWaitsForTheLargeRun:592
  function    TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext:695
  function    TestARunStoppedWhileItsLookaheadIsBlockedReturns:961
  function    TestTheLargeRunWaitsForAnInFlightChild:649
  function    TestTheLargeRunsOwnChildrenPassUnderItsExclusive:564

internal/ingestion/forkrun/lookahead_test.go
  function    TestGatedSourceRunsTodaysInterleaving:391
  function    TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome:635
  function    TestLookaheadOffRunsTodaysInterleaving:333
  function    TestALapsedSlotDoesNotEndTheCall:544

internal/ingestion/forkrun/admit_test.go
  function    TestAdmitModelsIsSharedByRunAndRequest:124

internal/ingestion/forkrun/vision_replay_manual_test.go
  function    TestManualReplayTheOracleRange:291

internal/ingestion/forkrun/toc_test.go
  function    TestRunnerRefusesTOCBeforeTheLedger:264
  function    TestRunnerTOCRangesCarryTheChatModel:143
  function    TestTOCIndexRequestIsWhatTheSidecarReads:104
  function    TestRunnerNonTOCRangesCarryNoChatModel:178
  function    TestRunnerCloudModeRefusesWithoutAChatKeyBeforeAnyWork:303

internal/ingestion/forkrun/record_manual_test.go
  function    TestManualRecordTheIndexedRun:179

internal/ingestion/service/fork_document.go
  method      runForkDocument:236

internal/ingestion/service/ingestion_service.go
  method      defaultRunDocumentTask:1280


exec
/bin/bash -lc 'rtk proxy git diff ef377c8cc..HEAD -- internal/ingestion/forkrun/vision_replay_manual_test.go internal/ingestion/forkrun/runner_test.go internal/ingestion/forkrun/lookahead_test.go internal/ingestion/forkrun/vision_test.go internal/ingestion/forkrun/visualgraph_test.go' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
diff --git a/internal/ingestion/forkrun/lookahead_test.go b/internal/ingestion/forkrun/lookahead_test.go
index 221055aff..ee1d37874 100644
--- a/internal/ingestion/forkrun/lookahead_test.go
+++ b/internal/ingestion/forkrun/lookahead_test.go
@@ -648,6 +648,7 @@ func TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome(t *testing.T) {
 			runner := testRunner(sidecar, pipeStore(), &fakePurger{})
 			provenance, _ := json.Marshal(runner.Provenance)
 			runner.Sidecar = processCanonical{fakeSidecar: sidecar, process: &ProcessSidecar{
+				Exclusion: NewChildExclusion(),
 				Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkCanonicalWorkdirHelperProcess$"},
 					Env: []string{"FORK_CANONICAL_HELPER=" + mode, "FORK_CANONICAL_HELPER_SEEN=" + seen, "FORK_CANONICAL_HELPER_PROVENANCE=" + string(provenance)}},
 				Limits: Limits{Canonical: testLimits()}}}
@@ -686,7 +687,7 @@ func TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome(t *testing.T) {
 func TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand(t *testing.T) {
 	env := make([]string, 1, 4)
 	env[0] = "BASE=1"
-	p := &ProcessSidecar{Command: visioncanonical.Command{Executable: "/nonexistent", Env: env}, Limits: Limits{Canonical: testLimits()}}
+	p := &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: "/nonexistent", Env: env}, Limits: Limits{Canonical: testLimits()}}
 	_, _ = p.Canonical(context.Background(), []byte("{}"), visioncanonical.Expected{}, "/tmp/docling/0123456789abcdef0123456789abcdef")
 	if full := p.Command.Env[:cap(p.Command.Env)]; len(p.Command.Env) != 1 || full[1] != "" {
 		t.Fatalf("the shared command's environment was written: %q", full)
diff --git a/internal/ingestion/forkrun/runner_test.go b/internal/ingestion/forkrun/runner_test.go
index dcd32d13d..7dc8af79e 100644
--- a/internal/ingestion/forkrun/runner_test.go
+++ b/internal/ingestion/forkrun/runner_test.go
@@ -67,8 +67,13 @@ type fakeSidecar struct {
 	tocRanges map[int]bool
 	// regionSkips is what a vision range with chunks reports (zero counts when nil).
 	regionSkips *visioncanonical.RegionSkips
+	// exclusion is what Run holds exclusive around a large document; the
+	// fake's own calls take nothing (ProcessSidecar's do).
+	exclusion *ChildExclusion
 }
 
+func (f *fakeSidecar) ChildExclusion() *ChildExclusion { return f.exclusion }
+
 func (f *fakeSidecar) Plan(_ context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
 	f.mu.Lock()
 	defer f.mu.Unlock()
@@ -362,6 +367,9 @@ var productionTextSparse = worker.QdrantSettings{SparseModel: "token", SparseVoc
 // (vision_sidecar/manifest.json source_head and sha256); its fake sidecar
 // returns the recorded result without checking it.
 func testRunner(sidecar *fakeSidecar, store *fakeStore, purger *fakePurger) *Runner {
+	if sidecar.exclusion == nil {
+		sidecar.exclusion = NewChildExclusion()
+	}
 	return &Runner{Sidecar: sidecar, Store: store, Purger: purger, Models: &fakeModels{}, EmbeddingBatchSize: 16, DocBulkSize: 4,
 		QdrantTextSparse: productionTextSparse,
 		Provenance: visioncanonical.Provenance{ForkCommit: "d0cfeec3800d8eb0a584a7ab3424deb4bb0b8ccb",
diff --git a/internal/ingestion/forkrun/vision_replay_manual_test.go b/internal/ingestion/forkrun/vision_replay_manual_test.go
index 39b74d666..205d4bedb 100644
--- a/internal/ingestion/forkrun/vision_replay_manual_test.go
+++ b/internal/ingestion/forkrun/vision_replay_manual_test.go
@@ -384,8 +384,9 @@ func TestManualReplayTheOracleRange(t *testing.T) {
 	}
 	// The same construction as ingestion/service.newForkRunner.
 	process := &forkrun.ProcessSidecar{
-		Command: visioncanonical.Command{Executable: sidecar.Python, Args: []string{"-B", filepath.Join(sidecar.Dir, "canonical.py")}, Env: sidecar.Env, Dir: sidecar.Dir},
-		Limits:  forkrun.ProcessLimits(), QdrantURL: cfg.GetQdrantConfig().Endpoint(), HTTPClient: &http.Client{Timeout: 120 * time.Second},
+		Exclusion: NewChildExclusion(),
+		Command:   visioncanonical.Command{Executable: sidecar.Python, Args: []string{"-B", filepath.Join(sidecar.Dir, "canonical.py")}, Env: sidecar.Env, Dir: sidecar.Dir},
+		Limits:    forkrun.ProcessLimits(), QdrantURL: cfg.GetQdrantConfig().Endpoint(), HTTPClient: &http.Client{Timeout: 120 * time.Second},
 		State: forkindex.SQLStateStore{DB: dao.DB, DAO: dao.NewSystemSettingsDAO()}, Tasks: forkindex.SQLTaskCheckpoint{DB: dao.DB, DAO: dao.NewTaskDAO()},
 		RemoveObj: func(ctx context.Context, bucket, key string) error { return objects.Remove(ctx, bucket, key) },
 		CollectionLock: func(key string, wait time.Duration) forkrun.Lock {
diff --git a/internal/ingestion/forkrun/vision_test.go b/internal/ingestion/forkrun/vision_test.go
index 1609b0edb..7b5e60875 100644
--- a/internal/ingestion/forkrun/vision_test.go
+++ b/internal/ingestion/forkrun/vision_test.go
@@ -610,8 +610,9 @@ func visionIndexInputs(tenant string) (visioncanonical.IndexRequest, IndexAttemp
 func leaseSidecar(t *testing.T, reg *memLocks, qdrantURL string, command string, visionWait time.Duration) *ProcessSidecar {
 	t.Helper()
 	return &ProcessSidecar{
-		Command: visioncanonical.Command{Executable: command, Args: []string{"-test.run=^TestForkIndexHelperProcess$"}, Env: []string{indexHelperEnv}},
-		Limits:  Limits{Index: testIndexLimits()}, QdrantURL: qdrantURL, HTTPClient: http.DefaultClient,
+		Exclusion: NewChildExclusion(),
+		Command:   visioncanonical.Command{Executable: command, Args: []string{"-test.run=^TestForkIndexHelperProcess$"}, Env: []string{indexHelperEnv}},
+		Limits:    Limits{Index: testIndexLimits()}, QdrantURL: qdrantURL, HTTPClient: http.DefaultClient,
 		State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
 		CollectionLock: func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
 		VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key, visionWait) },
diff --git a/internal/ingestion/forkrun/visualgraph_test.go b/internal/ingestion/forkrun/visualgraph_test.go
index df8ac1f84..f319c1f80 100644
--- a/internal/ingestion/forkrun/visualgraph_test.go
+++ b/internal/ingestion/forkrun/visualgraph_test.go
@@ -444,8 +444,9 @@ func newVGEnvPurged(t *testing.T, purged bool) *vgEnv {
 		t.Fatal(err)
 	}
 	e.sidecar = &ProcessSidecar{
-		Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkVGHelperProcess$"}},
-		Limits:  Limits{VisualGraph: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
+		Exclusion: NewChildExclusion(),
+		Command:   visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkVGHelperProcess$"}},
+		Limits:    Limits{VisualGraph: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
 		State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
 		// Slot 0 is the contended lock; the intent and the other slots are
 		// free.

exec
/bin/bash -lc "rtk proxy sed -n '44,100p' internal/ingestion/forkrun/large_source.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
// stop or a lost parent lease keeps its own error.
func holdLargeSource(ctx context.Context, doc *entity.Document, locks func(key string, wait time.Duration) Lock,
	wait, ttl, renewEvery time.Duration) (context.Context, func(), error) {
	if doc.Size <= largeSource {
		return ctx, func() {}, nil
	}
	if locks == nil {
		return nil, nil, errNoLargeSourceGate
	}
	if wait > 0 {
		common.Info("fork profile: large source waits for the large-source gate", zap.String("doc_id", doc.ID),
			zap.Int64("size", doc.Size), zap.String("gate", LargeSourceLease))
	}
	gate := SlotLock{Key: LargeSourceLease, Locks: locks, Wait: wait, TTL: ttl, RenewEvery: renewEvery}
	held, release, err := gate.Shared(ctx, 1)
	if errors.Is(err, ErrLeaseUnavailable) {
		return nil, nil, ErrLargeSourceBusy
	}
	if err != nil {
		return nil, nil, fmt.Errorf("large-source gate: %w", err)
	}
	return held, release, nil
}

// errNoLargeSourceGate is a large document on a path without a gate.
var errNoLargeSourceGate = errors.New("fork profile: no large-source gate is configured")

exec
/bin/bash -lc 'rtk codegraph callers runProcess --limit 100' in /home/jo/rf/ragflow_go-excl
 succeeded in 166ms:

Callers of "runProcess" (7):

function runProcess (go) — internal/visioncanonical/caller.go:66
function    CallEnrich
  internal/visioncanonical/enrich.go:135

function    CallAbstain
  internal/visioncanonical/abstain.go:121

function    reportProcess
  internal/visioncanonical/failure_test.go:35

function    CallVisualGraph
  internal/visioncanonical/visualgraph.go:165

function    CallPlan
  internal/visioncanonical/plan.go:128

function    Call
  internal/visioncanonical/caller.go:46

function    CallIndex
  internal/visioncanonical/index.go:198


exec
/bin/bash -lc "rtk proxy sed -n '30,110p' internal/visioncanonical/caller.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
// only a fully validated result. No output or partial result escapes on failure.
func Call(ctx context.Context, command Command, request []byte, expected Expected, limits Limits) (*Result, error) {
	if ctx == nil || !filepath.IsAbs(command.Executable) || (command.Dir != "" && !filepath.IsAbs(command.Dir)) {
		return nil, ErrConfig
	}
	if !validExpected(expected, limits) {
		return nil, ErrConfig
	}
	if len(request) > limits.MaxRequestBytes {
		return nil, ErrLimit
	}
	// Freeze input before validation and execution; never remarshal fork task data.
	request = bytes.Clone(request)
	if _, err := ValidateRequest(request, expected, limits); err != nil {
		return nil, err
	}
	output, err := runProcess(ctx, command, request, limits.MaxResultBytes, limits.MaxStderrBytes, limits.Timeout)
	if err != nil {
		return nil, err
	}
	result, err := ValidateResult(output, expected, limits)
	if err != nil {
		return nil, err
	}
	// Cancellation during validation fails closed too.
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

// runProcess runs one processor with the frozen request on stdin and returns
// its complete stdout. Output beyond the bounds, a nonzero exit, cancellation
// and the timeout all fail without returning partial output. A failure with a
// reported code may carry the fork's message from a strict fork-failure.v1
// stdout document (failureMessage); no other stdout of a failure is read.
func runProcess(ctx context.Context, command Command, request []byte, maxResult, maxStderr int, timeout time.Duration) ([]byte, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	processCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	cmd := exec.CommandContext(processCtx, command.Executable, command.Args...)
	cmd.Env = append([]string{}, command.Env...)
	cmd.Dir = command.Dir
	cmd.Stdin = bytes.NewReader(request)
	cmd.WaitDelay = 200 * time.Millisecond
	if err := configureProcess(cmd); err != nil {
		return nil, err
	}
	var exceeded atomic.Bool
	stdout := &boundedOutput{max: maxResult, capture: true, cancel: cancel, exceeded: &exceeded}
	stderr := &boundedOutput{max: maxStderr, capture: true, cancel: cancel, exceeded: &exceeded}
	cmd.Stdout, cmd.Stderr = stdout, stderr
	err := cmd.Run() // Run always waits/reaps after a successful Start.
	cleanupProcess(cmd)
	if exceeded.Load() {
		return nil, ErrLimit
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if err := processCtx.Err(); err != nil {
		return nil, err
	}
	if err != nil {
		if reason := lastLine(stderr.buf.Bytes()); reason != "" {
			return nil, &ProcessError{Code: reason, Message: failureMessage(stdout.buf.Bytes())}
		}
		return nil, ErrProcess
	}
	return stdout.buf.Bytes(), nil
}

// ProcessError is a processor failure that reported its code (boundaryCode).
// It is ErrProcess for errors.Is. Message is the fork's last negative-progress
// text from the failure document ("" when there is none or it is invalid); it
// is diagnostic text, never read for a code, and Error() leaves it out.
type ProcessError struct {
	Code    string
	Message string

exec
/bin/bash -lc "rtk proxy sed -n '15,50p' internal/visioncanonical/process_linux.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
		}
		err := syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		if errors.Is(err, syscall.ESRCH) {
			return os.ErrProcessDone
		}
		return err
	}
	return nil
}

func cleanupProcess(cmd *exec.Cmd) {
	// Also close off descendants left behind by a normally exiting processor.
	if cmd.Process != nil {
		_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
	}
}

exec
/bin/bash -lc "rtk proxy rg -n 'func NewChildExclusion|NewChildExclusion\\s*=' internal/ingestion/forkrun" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
internal/ingestion/forkrun/exclusion.go:52:func NewChildExclusion() *ChildExclusion {

exec
/bin/bash -lc 'rtk proxy nl -ba internal/ingestion/forkrun/exclusion_entries_test.go' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
     1	package forkrun
     2	
     3	import (
     4		"context"
     5		"encoding/json"
     6		"errors"
     7		"fmt"
     8		"io"
     9		"net/http"
    10		"net/http/httptest"
    11		"os"
    12		"path/filepath"
    13		"reflect"
    14		"sync"
    15		"sync/atomic"
    16		"testing"
    17		"time"
    18	
    19		"go.uber.org/zap"
    20	
    21		"ragflow/internal/entity"
    22		"ragflow/internal/visioncanonical"
    23	)
    24	
    25	// Pins of the child exclusion's wiring (p5_u2_exclusive_large_design.md E2):
    26	// every ProcessSidecar entry holds it shared around its child, before any
    27	// Kvrocks lease; Runner.Run holds it exclusive around a large document,
    28	// after the gate and before the source read, and its own children pass; the
    29	// waits end with the caller's context on every path that reaches them.
    30	
    31	const exclusionHelperEnv = "FORKRUN_EXCLUSION_HELPER"
    32	
    33	// TestForkExclusionHelperProcess is a fake sidecar of any mode: it reads its
    34	// request, records that it started in the file the environment names, and
    35	// waits to be killed.
    36	func TestForkExclusionHelperProcess(t *testing.T) {
    37		seen := os.Getenv(exclusionHelperEnv)
    38		if seen == "" {
    39			return
    40		}
    41		if _, err := io.ReadAll(os.Stdin); err != nil {
    42			os.Exit(2)
    43		}
    44		if os.WriteFile(seen, []byte("started"), 0o600) != nil {
    45			os.Exit(3)
    46		}
    47		time.Sleep(time.Minute)
    48		os.Exit(5)
    49	}
    50	
    51	// blockingChild is the helper's command and the file it writes once started.
    52	func blockingChild(t *testing.T) (visioncanonical.Command, string) {
    53		t.Helper()
    54		executable, err := os.Executable()
    55		if err != nil {
    56			t.Fatal(err)
    57		}
    58		seen := filepath.Join(t.TempDir(), "seen")
    59		return visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkExclusionHelperProcess$"},
    60			Env: []string{exclusionHelperEnv + "=" + seen}}, seen
    61	}
    62	
    63	// started reports whether the helper wrote seen within exclusionWait.
    64	func started(seen string) bool {
    65		for deadline := time.Now().Add(exclusionWait); time.Now().Before(deadline); time.Sleep(5 * time.Millisecond) {
    66			if _, err := os.Stat(seen); err == nil {
    67				return true
    68			}
    69		}
    70		return false
    71	}
    72	
    73	// entrySidecar is a ProcessSidecar on lock whose Kvrocks locks come from reg
    74	// and whose gateway talks to qdrantURL.
    75	func entrySidecar(lock *ChildExclusion, reg *memLocks, command visioncanonical.Command, qdrantURL string) *ProcessSidecar {
    76		return &ProcessSidecar{Exclusion: lock, Command: command,
    77			Limits:    Limits{Plan: testLimits(), Canonical: testLimits(), Index: testIndexLimits(), Enrich: testIndexLimits(), VisualGraph: testIndexLimits()},
    78			QdrantURL: qdrantURL, HTTPClient: http.DefaultClient, State: noState{}, Tasks: noTasks{},
    79			RemoveObj:      func(context.Context, string, string) error { return nil },
    80			CollectionLock: func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
    81			VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
    82			LockTTL:        time.Minute, LockRenewEvery: 10 * time.Second, StopTimeout: 5 * time.Second}
    83	}
    84	
    85	// planInputs is a valid plan request of the fixture document.
    86	func planInputs() visioncanonical.PlanRequest {
    87		in := testInput()
    88		scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: *in.Task.PipelineLogID}
    89		return planRequest(in, scope, visioncanonical.Source{Name: "doc.pdf", SHA256: "x", BytesB64: ""}, map[string]any{}, map[string]any{})
    90	}
    91	
    92	// plainIndexInputs is a valid index request and attempt of a range without
    93	// vision or a chat model.
    94	func plainIndexInputs() (visioncanonical.IndexRequest, IndexAttempt) {
    95		row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
    96		scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
    97		return visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1", Scope: scope, Profile: "p",
    98				Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1"},
    99			IndexAttempt{CurrentGeneration: noSettingsChange, Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1",
   100				DocEnabled: true, Chunks: []json.RawMessage{row}}
   101	}
   102	
   103	// enrichUpstream is a Qdrant with one text point of the enrich fixture's
   104	// document.
   105	func enrichUpstream(t *testing.T) *httptest.Server {
   106		t.Helper()
   107		q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
   108		upstream := httptest.NewServer(q)
   109		t.Cleanup(upstream.Close)
   110		return upstream
   111	}
   112	
   113	// exclusionSidecar is the recorded sidecar of a run under the exclusion: each
   114	// call is logged into reg with whether the exclusive is held, then served by
   115	// the fake, by a hold, or by a real ProcessSidecar on the same lock.
   116	type exclusionSidecar struct {
   117		*fakeSidecar
   118		lock *ChildExclusion
   119		reg  *memLocks
   120		// real serves the entries named true.
   121		real                               *ProcessSidecar
   122		realPlan, realCanonical, realIndex bool
   123		// planHold, when set, blocks every fake plan until it is closed.
   124		planHold chan struct{}
   125		// planStarted is closed (once) when a plan reaches the hold.
   126		planStarted chan struct{}
   127		planOnce    sync.Once
   128	}
   129	
   130	func (s *exclusionSidecar) ChildExclusion() *ChildExclusion { return s.lock }
   131	
   132	func (s *exclusionSidecar) note(kind string) {
   133		_, exclusive, _ := s.lock.state()
   134		s.reg.log(fmt.Sprintf("%s exclusive: %v", kind, exclusive))
   135	}
   136	
   137	func (s *exclusionSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
   138		s.note("plan")
   139		if s.realPlan {
   140			return s.real.Plan(ctx, request)
   141		}
   142		if s.planHold != nil {
   143			s.planOnce.Do(func() { close(s.planStarted) })
   144			select {
   145			case <-s.planHold:
   146			case <-ctx.Done():
   147				return nil, ctx.Err()
   148			}
   149		}
   150		return s.fakeSidecar.Plan(ctx, request)
   151	}
   152	
   153	func (s *exclusionSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
   154		s.note("canonical")
   155		if s.realCanonical {
   156			return s.real.Canonical(ctx, request, expected, workdir)
   157		}
   158		return s.fakeSidecar.Canonical(ctx, request, expected, workdir)
   159	}
   160	
   161	func (s *exclusionSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
   162		s.note("index")
   163		if s.realIndex {
   164			return s.real.Index(ctx, request, attempt)
   165		}
   166		return s.fakeSidecar.Index(ctx, request, attempt)
   167	}
   168	
   169	// exclusionStore logs the source read with whether the exclusive is held.
   170	type exclusionStore struct {
   171		*fakeStore
   172		lock *ChildExclusion
   173		reg  *memLocks
   174	}
   175	
   176	func (s exclusionStore) SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error) {
   177		_, exclusive, _ := s.lock.state()
   178		s.reg.log(fmt.Sprintf("source exclusive: %v", exclusive))
   179		return s.fakeStore.SourceBytes(ctx, doc)
   180	}
   181	
   182	// gateStateLock is the gate lock logging whether the exclusive is held when
   183	// the gate is taken and when it is released.
   184	type gateStateLock struct {
   185		Lock
   186		lock *ChildExclusion
   187		reg  *memLocks
   188	}
   189	
   190	func (l gateStateLock) AcquireWithin(ctx context.Context) (bool, error) {
   191		ok, err := l.Lock.AcquireWithin(ctx)
   192		if ok {
   193			_, exclusive, _ := l.lock.state()
   194			l.reg.log(fmt.Sprintf("exclusive at gate acquire: %v", exclusive))
   195		}
   196		return ok, err
   197	}
   198	
   199	func (l gateStateLock) Release(ctx context.Context) bool {
   200		_, exclusive, _ := l.lock.state()
   201		l.reg.log(fmt.Sprintf("exclusive at gate release: %v", exclusive))
   202		return l.Lock.Release(ctx)
   203	}
   204	
   205	// exclusionRunner is a runner over the recorded sidecar on lock, the gate on
   206	// reg, and the logging store.
   207	func exclusionRunner(t *testing.T, lock *ChildExclusion, reg *memLocks, fake *fakeSidecar) (*Runner, *exclusionSidecar) {
   208		t.Helper()
   209		store := gateStoreFixture()
   210		runner := testRunner(fake, store, &fakePurger{})
   211		sidecar := &exclusionSidecar{fakeSidecar: fake, lock: lock, reg: reg}
   212		runner.Sidecar = sidecar
   213		runner.Store = exclusionStore{fakeStore: store, lock: lock, reg: reg}
   214		runner.LockTTL, runner.LockRenewEvery = time.Minute, 10*time.Millisecond
   215		runner.LargeSourceLock = func(key string, wait time.Duration) Lock {
   216			return gateStateLock{Lock: reg.lock(key, wait), lock: lock, reg: reg}
   217		}
   218		return runner, sidecar
   219	}
   220	
   221	// runAsync runs Run in a goroutine; done carries its error.
   222	func runAsync(runner *Runner, ctx context.Context) (done chan error) {
   223		done = make(chan error, 1)
   224		go func() {
   225			_, err := runner.Run(ctx, testInput(), nil)
   226			done <- err
   227		}()
   228		return done
   229	}
   230	
   231	func awaitRun(t *testing.T, done chan error) error {
   232		t.Helper()
   233		select {
   234		case err := <-done:
   235			return err
   236		case <-time.After(exclusionWait):
   237			t.Fatal("the run never returned")
   238			return nil
   239		}
   240	}
   241	
   242	func hasEvent(events []string, event string) bool {
   243		for _, e := range events {
   244			if e == event {
   245				return true
   246			}
   247		}
   248		return false
   249	}
   250	
   251	func indexOf(events []string, event string) int {
   252		for i, e := range events {
   253			if e == event {
   254				return i
   255			}
   256		}
   257		return -1
   258	}
   259	
   260	// noExclusionSidecar is a Sidecar without ChildExclusion().
   261	type noExclusionSidecar struct{ Sidecar }
   262	
   263	// E2 nil lock: on a sidecar without the exclusion every entry fails before
   264	// its child; Run refuses a large document on a Sidecar without the lock
   265	// before the source read.
   266	func TestEntriesRefuseWithoutTheChildExclusion(t *testing.T) {
   267		command, seen := blockingChild(t)
   268		reg := newMemLocks()
   269		sidecar := entrySidecar(nil, reg, command, enrichUpstream(t).URL)
   270		ctx := context.Background()
   271		if _, err := sidecar.Plan(ctx, planInputs()); !errors.Is(err, errNoChildExclusion) {
   272			t.Fatalf("plan: %v", err)
   273		}
   274		if _, err := sidecar.Canonical(ctx, []byte("{}"), visioncanonical.Expected{}, ""); !errors.Is(err, errNoChildExclusion) {
   275			t.Fatalf("canonical: %v", err)
   276		}
   277		request, attempt := plainIndexInputs()
   278		if _, err := sidecar.Index(ctx, request, attempt); !errors.Is(err, errNoChildExclusion) {
   279			t.Fatalf("index: %v", err)
   280		}
   281		var written []string
   282		enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
   283		if _, err := sidecar.Enrich(ctx, enrichRequest, enrichAttempt); !errors.Is(err, errNoChildExclusion) {
   284			t.Fatalf("enrich: %v", err)
   285		}
   286		e := newVGEnv(t)
   287		e.sidecar.Exclusion = nil
   288		run, err := e.run(ctx, acquireStep(), resultStep("ok", "", false))
   289		if !errors.Is(err, errNoChildExclusion) || run.Outcome != VisualGraphFailed || run.Mutated {
   290			t.Fatalf("visual graph: %v, outcome %v, mutated %v", err, run.Outcome, run.Mutated)
   291		}
   292		if _, err := os.Stat(seen); err == nil || len(reg.snapshot()) != 0 {
   293			t.Fatalf("a child started (%v) or a lock was taken (%v) without the exclusion", err == nil, reg.snapshot())
   294		}
   295	
   296		lowerLargeSource(t)
   297		for name, sidecar := range map[string]Sidecar{
   298			"no method": noExclusionSidecar{&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}},
   299			"nil lock":  &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)},
   300		} {
   301			t.Run(name, func(t *testing.T) {
   302				reg := newMemLocks()
   303				fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
   304				runner, _ := exclusionRunner(t, NewChildExclusion(), reg, fake)
   305				runner.Sidecar = sidecar
   306				_, err := runner.Run(context.Background(), testInput(), nil)
   307				if !errors.Is(err, errNoChildExclusion) || fake.planned != 0 {
   308					t.Fatalf("err = %v, plans %d; want refused", err, fake.planned)
   309				}
   310				if events := reg.snapshot(); len(events) != 4 || events[1] != "exclusive at gate acquire: false" || hasEvent(events, "source exclusive: false") {
   311					t.Fatalf("events = %v; want the gate taken and released around the refusal, no read", events)
   312				}
   313			})
   314		}
   315	}
   316	
   317	// E2 each entry holds shared while its child runs: Plan, Index and Enrich
   318	// hold it from before the child started until after it returned (Canonical:
   319	// TestCanonicalHoldsSharedAroundTheChild, VisualGraph:
   320	// TestVisualGraphHoldsSharedAroundTheChild).
   321	func TestEntriesHoldSharedAroundTheChild(t *testing.T) {
   322		var written []string
   323		enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
   324		indexRequest, indexAttempt := plainIndexInputs()
   325		// Enrich reports a killed child in its EnrichCall, not as an error.
   326		for name, c := range map[string]struct {
   327			call  func(ctx context.Context, s *ProcessSidecar) error
   328			fails bool
   329		}{
   330			"plan": {func(ctx context.Context, s *ProcessSidecar) error { _, err := s.Plan(ctx, planInputs()); return err }, true},
   331			"index": {func(ctx context.Context, s *ProcessSidecar) error {
   332				_, err := s.Index(ctx, indexRequest, indexAttempt)
   333				return err
   334			}, true},
   335			"enrich": {func(ctx context.Context, s *ProcessSidecar) error {
   336				_, err := s.Enrich(ctx, enrichRequest, enrichAttempt)
   337				return err
   338			}, false},
   339		} {
   340			t.Run(name, func(t *testing.T) {
   341				command, seen := blockingChild(t)
   342				lock := NewChildExclusion()
   343				sidecar := entrySidecar(lock, newMemLocks(), command, enrichUpstream(t).URL)
   344				ctx, cancel := context.WithCancel(context.Background())
   345				defer cancel()
   346				done := make(chan error, 1)
   347				go func() { done <- c.call(ctx, sidecar) }()
   348				if !started(seen) {
   349					t.Fatal("the child never started")
   350				}
   351				if shared, exclusive, _ := lock.state(); shared != 1 || exclusive {
   352					t.Fatalf("holders %d, exclusive %v while the child runs; want 1, false", shared, exclusive)
   353				}
   354				cancel()
   355				select {
   356				case err := <-done:
   357					if c.fails && err == nil {
   358						t.Fatal("the killed child succeeded")
   359					}
   360				case <-time.After(exclusionWait):
   361					t.Fatal("the entry never returned after the stop")
   362				}
   363				if shared, _, _ := lock.state(); shared != 0 {
   364					t.Fatalf("holders %d after the call; want 0", shared)
   365				}
   366			})
   367		}
   368	}
   369	
   370	// E2 each entry holds shared while its child runs: Canonical with a request
   371	// that reaches the child.
   372	func TestCanonicalHoldsSharedAroundTheChild(t *testing.T) {
   373		command, seen := blockingChild(t)
   374		lock := NewChildExclusion()
   375		sidecar := entrySidecar(lock, newMemLocks(), command, "http://qdrant.invalid")
   376		fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
   377		runner := testRunner(fake, gateStoreFixture(), &fakePurger{})
   378		runner.Sidecar = processCanonical{fakeSidecar: fake, process: sidecar}
   379		ctx, cancel := context.WithCancel(context.Background())
   380		defer cancel()
   381		done := runAsync(runner, ctx)
   382		if !started(seen) {
   383			t.Fatal("the child never started")
   384		}
   385		if shared, exclusive, _ := lock.state(); shared != 1 || exclusive {
   386			t.Fatalf("holders %d, exclusive %v while the child runs; want 1, false", shared, exclusive)
   387		}
   388		cancel()
   389		if err := awaitRun(t, done); !errors.Is(err, context.Canceled) {
   390			t.Fatalf("err = %v; want the stop", err)
   391		}
   392		if shared, _, _ := lock.state(); shared != 0 {
   393			t.Fatalf("holders %d after the run; want 0", shared)
   394		}
   395	}
   396	
   397	// E2 each entry holds shared while its child runs: VisualGraph.
   398	func TestVisualGraphHoldsSharedAroundTheChild(t *testing.T) {
   399		e := newVGEnv(t)
   400		lock := NewChildExclusion()
   401		e.sidecar.Exclusion = lock
   402		ctx, cancel := context.WithCancel(context.Background())
   403		defer cancel()
   404		var shared int
   405		var exclusive bool
   406		e.barriers["observe"] = func() {
   407			shared, exclusive, _ = lock.state()
   408			cancel()
   409		}
   410		run, err := e.run(ctx, barrierStep("observe"), acquireStep(), resultStep("ok", "", false))
   411		if !errors.Is(err, context.Canceled) || run.Outcome != VisualGraphShutdown {
   412			t.Fatalf("err %v, outcome %v", err, run.Outcome)
   413		}
   414		if shared != 1 || exclusive {
   415			t.Fatalf("holders %d, exclusive %v while the child ran; want 1, false", shared, exclusive)
   416		}
   417		if shared, _, _ := lock.state(); shared != 0 {
   418			t.Fatalf("holders %d after the call; want 0", shared)
   419		}
   420	}
   421	
   422	// E2 shared before the leases: an Index blocked at shared holds no vision
   423	// lease and an Enrich blocked at shared holds no tenant lock; each takes its
   424	// lease once the exclusive released.
   425	func TestEntriesTakeSharedBeforeTheirLeases(t *testing.T) {
   426		var written []string
   427		enrichRequest, enrichAttempt := enrichRequestAttempt(&written)
   428		idle, _ := idleQdrant(t)
   429		// Enrich reports its child's start failure in its EnrichCall, not as an
   430		// error.
   431		for name, c := range map[string]struct {
   432			call   func(ctx context.Context, s *ProcessSidecar) error
   433			lease  string
   434			qdrant string
   435			fails  bool
   436		}{
   437			"index": {func(ctx context.Context, s *ProcessSidecar) error {
   438				request, attempt := visionIndexInputs("t1")
   439				_, err := s.Index(ctx, request, attempt)
   440				return err
   441			}, "acquire " + VisionRuntimeLease, idle.URL, true},
   442			"enrich": {func(ctx context.Context, s *ProcessSidecar) error {
   443				_, err := s.Enrich(ctx, enrichRequest, enrichAttempt)
   444				return err
   445			}, "acquire " + IntentKey(IndexLockKey("ragflow_t1")), enrichUpstream(t).URL, false},
   446		} {
   447			t.Run(name, func(t *testing.T) {
   448				lock := NewChildExclusion()
   449				reg := newMemLocks()
   450				sidecar := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, c.qdrant)
   451				_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
   452				if err != nil {
   453					t.Fatal(err)
   454				}
   455				done := make(chan error, 1)
   456				go func() { done <- c.call(context.Background(), sidecar) }()
   457				if !stillWaiting(doneOf(done)) {
   458					t.Fatal("the entry returned under the exclusive")
   459				}
   460				if events := reg.snapshot(); len(events) != 0 {
   461					t.Fatalf("lock events %v while blocked at shared; want none", events)
   462				}
   463				releaseExclusive()
   464				select {
   465				case err := <-done:
   466					if (c.fails && err == nil) || errors.Is(err, context.Canceled) {
   467						t.Fatalf("err = %v; want the child's start failure", err)
   468					}
   469				case <-time.After(exclusionWait):
   470					t.Fatal("the entry never returned after the release")
   471				}
   472				if events := reg.snapshot(); len(events) == 0 || events[0] != c.lease {
   473					t.Fatalf("lock events %v; want %s first", events, c.lease)
   474				}
   475			})
   476		}
   477	}
   478	
   479	// doneOf is a done channel closed once errs delivers; errs keeps its value.
   480	func doneOf(errs chan error) <-chan struct{} {
   481		done := make(chan struct{})
   482		go func() {
   483			err := <-errs
   484			errs <- err
   485			close(done)
   486		}()
   487		return done
   488	}
   489	
   490	// E2 deadlock cell: an ordinary Index already holding the vision lease while
   491	// the large run waits exclusive completes; the large run then proceeds.
   492	func TestAnIndexHoldingTheVisionLeaseCompletesBeforeTheLargeRun(t *testing.T) {
   493		lowerLargeSource(t)
   494		executable, err := os.Executable()
   495		if err != nil {
   496			t.Fatal(err)
   497		}
   498		lock := NewChildExclusion()
   499		reg := newMemLocks()
   500		server, q := idleQdrant(t)
   501		index := leaseSidecar(t, reg, server.URL, executable, time.Second)
   502		index.Exclusion = lock
   503		indexCtx, stopIndex := context.WithCancel(context.Background())
   504		defer stopIndex()
   505		indexDone := make(chan error, 1)
   506		request, attempt := visionIndexInputs("t1")
   507		go func() { _, err := index.Index(indexCtx, request, attempt); indexDone <- err }()
   508		select {
   509		case <-q.upserted:
   510		case <-time.After(20 * time.Second):
   511			t.Fatal("the range never reached the gateway")
   512		}
   513		runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
   514		runDone := runAsync(runner, context.Background())
   515		if !stillWaiting(doneOf(runDone)) || hasEvent(reg.snapshot(), "source exclusive: true") {
   516			t.Fatalf("the large run read its source beside an index child: %v", reg.snapshot())
   517		}
   518		if _, _, pending := lock.state(); pending != 1 {
   519			t.Fatalf("pending %d; want the large run waiting", pending)
   520		}
   521		stopIndex()
   522		if err := <-indexDone; err == nil {
   523			t.Fatal("the stopped index succeeded")
   524		}
   525		if err := awaitRun(t, runDone); err != nil {
   526			t.Fatal(err)
   527		}
   528		events := reg.snapshot()
   529		if released, read := indexOf(events, "release "+VisionRuntimeLease), indexOf(events, "source exclusive: true"); released < 0 || read < released {
   530			t.Fatalf("events = %v; want the vision lease released before the large run's read", events)
   531		}
   532	}
   533	
   534	// E2 large run: exclusive taken after the gate and before the source read,
   535	// held through every child, released when Run returns and before the gate;
   536	// on success and on failure.
   537	func TestRunHoldsExclusiveInsideTheGateAroundALargeSource(t *testing.T) {
   538		lowerLargeSource(t)
   539		for name, indexErr := range map[string]error{"success": nil, "failure": errors.New("index process exited 1")} {
   540			t.Run(name, func(t *testing.T) {
   541				lock := NewChildExclusion()
   542				reg := newMemLocks()
   543				runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t), indexErr: indexErr})
   544				_, err := runner.Run(context.Background(), testInput(), nil)
   545				want := []string{"acquire " + LargeSourceLease, "exclusive at gate acquire: false", "source exclusive: true", "plan exclusive: true",
   546					"canonical exclusive: true", "index exclusive: true", "canonical exclusive: true", "index exclusive: true",
   547					"exclusive at gate release: false", "release " + LargeSourceLease}
   548				if indexErr != nil {
   549					want = append(want[:6:6], want[8:]...)
   550				}
   551				if !errors.Is(err, indexErr) || !reflect.DeepEqual(reg.snapshot(), want) {
   552					t.Fatalf("err = %v, events = %v; want %v", err, reg.snapshot(), want)
   553				}
   554				if shared, exclusive, pending := lock.state(); shared != 0 || exclusive || pending != 0 {
   555					t.Fatalf("holders %d, exclusive %v, pending %d after the run; want nothing held", shared, exclusive, pending)
   556				}
   557			})
   558		}
   559	}
   560	
   561	// E2 large run's own children: the plan, canonical and index entries of the
   562	// real sidecar pass under the run's exclusive (the owner on the context),
   563	// each reaching its child.
   564	func TestTheLargeRunsOwnChildrenPassUnderItsExclusive(t *testing.T) {
   565		lowerLargeSource(t)
   566		for _, entry := range []string{"plan", "canonical", "index"} {
   567			t.Run(entry, func(t *testing.T) {
   568				lock := NewChildExclusion()
   569				reg := newMemLocks()
   570				server, _ := idleQdrant(t)
   571				real := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, server.URL)
   572				runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
   573				sidecar.real = real
   574				sidecar.realPlan, sidecar.realCanonical, sidecar.realIndex = entry == "plan", entry == "canonical", entry == "index"
   575				err := awaitRun(t, runAsync(runner, context.Background()))
   576				if err == nil || errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
   577					t.Fatalf("err = %v; want the child's start failure", err)
   578				}
   579				if !hasEvent(reg.snapshot(), entry+" exclusive: true") {
   580					t.Fatalf("events = %v; want the %s entry called under the exclusive", reg.snapshot(), entry)
   581				}
   582				if entry == "index" && !hasEvent(reg.snapshot(), "acquire "+IndexLockKey(TenantCollection("trial-tenant"))) {
   583					t.Fatalf("events = %v; want the index entry past shared at its tenant lock", reg.snapshot())
   584				}
   585			})
   586		}
   587	}
   588	
   589	// E2 ordinary arrives under exclusive: an ordinary entry waits, the wait is
   590	// logged with both ids and its length, and the entry starts after Run
   591	// returned.
   592	func TestAnOrdinaryChildWaitsForTheLargeRun(t *testing.T) {
   593		lowerLargeSource(t)
   594		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
   595		lock := NewChildExclusion()
   596		reg := newMemLocks()
   597		runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
   598		sidecar.planHold, sidecar.planStarted = make(chan struct{}), make(chan struct{})
   599		runDone := runAsync(runner, context.Background())
   600		select {
   601		case <-sidecar.planStarted:
   602		case <-time.After(exclusionWait):
   603			t.Fatal("the large run never reached its plan")
   604		}
   605		ordinary := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
   606		request := planInputs()
   607		request.Scope.DocID = "ordinary"
   608		ordinaryDone := make(chan error, 1)
   609		go func() {
   610			_, err := ordinary.Plan(context.Background(), request)
   611			reg.log("ordinary plan returned")
   612			ordinaryDone <- err
   613		}()
   614		if !stillWaiting(doneOf(ordinaryDone)) {
   615			t.Fatal("the ordinary plan ran beside the large run")
   616		}
   617		close(sidecar.planHold)
   618		if err := awaitRun(t, runDone); err != nil {
   619			t.Fatal(err)
   620		}
   621		reg.log("large run returned")
   622		select {
   623		case err := <-ordinaryDone:
   624			if err == nil || errors.Is(err, context.Canceled) {
   625				t.Fatalf("ordinary plan: %v; want the child's start failure", err)
   626			}
   627		case <-time.After(exclusionWait):
   628			t.Fatal("the ordinary plan never returned")
   629		}
   630		events := reg.snapshot()
   631		if large, ordinary := indexOf(events, "large run returned"), indexOf(events, "ordinary plan returned"); ordinary < large {
   632			t.Fatalf("events = %v; want the ordinary plan after the large run returned", events)
   633		}
   634		waits := logLines(logs, "fork profile: child waits for the exclusive large run")
   635		if len(waits) != 1 {
   636			t.Fatalf("wait lines %d; want one", len(waits))
   637		}
   638		if fields := waits[0].ContextMap(); fields["doc_id"] != "ordinary" || fields["kind"] != "plan" || fields["large_doc_id"] != "docling_outline" {
   639			t.Fatalf("wait line fields %v", fields)
   640		}
   641		waited := logLines(logs, "fork profile: child waited for the exclusive large run")
   642		if len(waited) != 1 || waited[0].ContextMap()["wait_seconds"].(float64) <= 0 {
   643			t.Fatalf("wait-end lines %v; want one with the wait in seconds", waited)
   644		}
   645	}
   646	
   647	// E2 large arrives during an in-flight child: the large run waits, the drain
   648	// is logged, and the run starts right after that child returned.
   649	func TestTheLargeRunWaitsForAnInFlightChild(t *testing.T) {
   650		lowerLargeSource(t)
   651		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
   652		lock := NewChildExclusion()
   653		reg := newMemLocks()
   654		command, seen := blockingChild(t)
   655		ordinary := entrySidecar(lock, reg, command, "http://qdrant.invalid")
   656		ordinaryCtx, stopOrdinary := context.WithCancel(context.Background())
   657		defer stopOrdinary()
   658		ordinaryDone := make(chan error, 1)
   659		request := planInputs()
   660		request.Scope.DocID = "ordinary"
   661		go func() {
   662			_, err := ordinary.Plan(ordinaryCtx, request)
   663			reg.log("ordinary plan returned")
   664			ordinaryDone <- err
   665		}()
   666		if !started(seen) {
   667			t.Fatal("the ordinary child never started")
   668		}
   669		runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
   670		runDone := runAsync(runner, context.Background())
   671		if !stillWaiting(doneOf(runDone)) || hasEvent(reg.snapshot(), "source exclusive: true") {
   672			t.Fatalf("the large run read its source beside a child: %v", reg.snapshot())
   673		}
   674		stopOrdinary()
   675		if err := awaitRun(t, runDone); err != nil {
   676			t.Fatal(err)
   677		}
   678		<-ordinaryDone
   679		events := reg.snapshot()
   680		if returned, read := indexOf(events, "ordinary plan returned"), indexOf(events, "source exclusive: true"); returned < 0 || read < returned {
   681			t.Fatalf("events = %v; want the child returned before the large run's read", events)
   682		}
   683		drain := logLines(logs, "fork profile: large run waits for children to return")
   684		if len(drain) != 1 {
   685			t.Fatalf("drain lines %d; want one", len(drain))
   686		}
   687		if fields := drain[0].ContextMap(); fields["doc_id"] != "docling_outline" || fields["children"] != int64(1) || !reflect.DeepEqual(fields["kinds"], []any{"plan"}) {
   688			t.Fatalf("drain line fields %v", fields)
   689		}
   690	}
   691	
   692	// E2 ordinary wait + stop / lost run lease: an ordinary run blocked at its
   693	// plan's shared take returns the context error on a stop, and a lost lease
   694	// (never context.Canceled) when its run lease lapsed.
   695	func TestAnOrdinaryRunBlockedAtSharedEndsWithItsContext(t *testing.T) {
   696		for name, cause := range map[string]error{"stop": context.Canceled, "lost run lease": errLeaseLost} {
   697			t.Run(name, func(t *testing.T) {
   698				lock := NewChildExclusion()
   699				reg := newMemLocks()
   700				runner, sidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
   701				sidecar.real = entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
   702				sidecar.realPlan = true
   703				_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
   704				if err != nil {
   705					t.Fatal(err)
   706				}
   707				defer releaseExclusive()
   708				ctx, cancel := context.WithCancelCause(context.Background())
   709				done := runAsync(runner, ctx)
   710				if !stillWaiting(doneOf(done)) {
   711					t.Fatal("the ordinary run passed the exclusive")
   712				}
   713				cancel(cause)
   714				err = awaitRun(t, done)
   715				if cause == errLeaseLost {
   716					if !LeaseLost(ctx, err) || errors.Is(err, context.Canceled) {
   717						t.Fatalf("err = %v; want a lost lease without context.Canceled", err)
   718					}
   719					return
   720				}
   721				if !errors.Is(err, context.Canceled) || LeaseLost(ctx, err) {
   722					t.Fatalf("err = %v; want the context error", err)
   723				}
   724			})
   725		}
   726	}
   727	
   728	// E2 large wait + stop / lost gate lease: a large run blocked at exclusive
   729	// returns the context error on a stop; a gate lease lost during the wait is a
   730	// lost lease through leaseError, never a user stop.
   731	func TestALargeRunBlockedAtExclusiveEndsWithItsContext(t *testing.T) {
   732		lowerLargeSource(t)
   733		for _, name := range []string{"stop", "lost gate lease"} {
   734			t.Run(name, func(t *testing.T) {
   735				lock := NewChildExclusion()
   736				reg := newMemLocks()
   737				releaseShared, err := lock.Shared(context.Background(), "plan", "ordinary")
   738				if err != nil {
   739					t.Fatal(err)
   740				}
   741				defer releaseShared()
   742				runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
   743				renew := &atomic.Bool{}
   744				renew.Store(true)
   745				if name == "lost gate lease" {
   746					runner.LockTTL, runner.LockRenewEvery = 60*time.Millisecond, 20*time.Millisecond
   747					runner.LargeSourceLock = func(key string, wait time.Duration) Lock {
   748						return lapsingLock{Lock: reg.lock(key, wait), renew: renew}
   749					}
   750				}
   751				parent, cancel := context.WithCancel(context.Background())
   752				defer cancel()
   753				done := runAsync(runner, parent)
   754				if !stillWaiting(doneOf(done)) || hasEvent(reg.snapshot(), "source exclusive: true") {
   755					t.Fatal("the large run passed a shared holder")
   756				}
   757				if name == "stop" {
   758					cancel()
   759					if err := awaitRun(t, done); !errors.Is(err, context.Canceled) || LeaseLost(parent, err) {
   760						t.Fatalf("err = %v; want the context error", err)
   761					}
   762				} else {
   763					renew.Store(false)
   764					if err := awaitRun(t, done); !LeaseLost(parent, err) || errors.Is(err, context.Canceled) {
   765						t.Fatalf("err = %v; want a lost lease without context.Canceled", err)
   766					}
   767				}
   768				if _, exclusive, pending := lock.state(); exclusive || pending != 0 {
   769					t.Fatalf("exclusive %v, pending %d after the wait ended; want nothing", exclusive, pending)
   770				}
   771				if events := reg.snapshot(); events[len(events)-1] != "release "+LargeSourceLease {
   772					t.Fatalf("events = %v; want the gate released", events)
   773				}
   774			})
   775		}
   776	}
   777	
   778	// E2 backfill, large document: with the gate free the backfill's plan runs
   779	// under shared only, never exclusive (the accepted exception); with the gate
   780	// held it is ErrLargeSourceBusy before any plan
   781	// (TestBackfillLeavesTheMarkerWhileTheGateIsHeld).
   782	func TestBackfillPlansALargeSourceUnderSharedOnly(t *testing.T) {
   783		lowerLargeSource(t)
   784		reg := newMemLocks()
   785		backfill, _ := gateBackfill(t, reg)
   786		command, seen := blockingChild(t)
   787		lock := NewChildExclusion()
   788		backfill.Planner = entrySidecar(lock, reg, command, "http://qdrant.invalid")
   789		ctx, cancel := context.WithCancel(context.Background())
   790		defer cancel()
   791		done := make(chan error, 1)
   792		go func() { _, _, err := backfill.Queue(ctx, "doc-1"); done <- err }()
   793		if !started(seen) {
   794			t.Fatal("the plan child never started")
   795		}
   796		if shared, exclusive, pending := lock.state(); shared != 1 || exclusive || pending != 0 {
   797			t.Fatalf("holders %d, exclusive %v, pending %d during the backfill's plan; want 1, false, 0", shared, exclusive, pending)
   798		}
   799		if events := reg.snapshot(); !reflect.DeepEqual(events, []string{"acquire " + LargeSourceLease, "source"}) {
   800			t.Fatalf("events = %v; want the gate and the read", events)
   801		}
   802		cancel()
   803		select {
   804		case err := <-done:
   805			if err == nil {
   806				t.Fatal("the stopped backfill queued")
   807			}
   808		case <-time.After(exclusionWait):
   809			t.Fatal("Queue never returned")
   810		}
   811		if shared, _, _ := lock.state(); shared != 0 {
   812			t.Fatalf("holders %d after Queue; want 0", shared)
   813		}
   814	}
   815	
   816	// E2 backfill, small document: its plan is blocked behind a large run; an
   817	// ingestor stop ends the wait and ResolveMarker leaves the marker uncounted.
   818	func TestBackfillOfASmallSourceBlockedBehindALargeRunLeavesTheMarkerOnStop(t *testing.T) {
   819		reg := newMemLocks()
   820		backfill, planner := gateBackfill(t, reg)
   821		lock := NewChildExclusion()
   822		backfill.Planner = entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
   823		_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
   824		if err != nil {
   825			t.Fatal(err)
   826		}
   827		defer releaseExclusive()
   828		db := backfill.Rows.DB
   829		ctx, cancel := context.WithCancel(context.Background())
   830		type outcome struct {
   831			got string
   832			err error
   833		}
   834		done := make(chan outcome, 1)
   835		go func() {
   836			got, err := backfill.ResolveMarker(ctx, dueMarker(t, db, "doc-1"))
   837			done <- outcome{got, err}
   838		}()
   839		select {
   840		case o := <-done:
   841			t.Fatalf("ResolveMarker returned %q, %v under the large run", o.got, o.err)
   842		case <-time.After(settle):
   843		}
   844		cancel()
   845		select {
   846		case o := <-done:
   847			if m := markerOf(t, db, "doc-1"); o.got != MarkerLeft || !errors.Is(o.err, context.Canceled) || m == nil || m.RetryCount != 0 {
   848				t.Fatalf("%q, %v, marker %+v; want left on the stop, uncounted", o.got, o.err, m)
   849			}
   850		case <-time.After(exclusionWait):
   851			t.Fatal("ResolveMarker never returned after the stop")
   852		}
   853		if len(planner.calls) != 0 {
   854			t.Fatalf("fake plans %d; want none", len(planner.calls))
   855		}
   856	}
   857	
   858	// E2 VG wait + stop / lost lease: a build blocked at shared ends as shutdown
   859	// on a stop and as lease_lost on a lost build lease, never failed, with no
   860	// wipe.
   861	func TestVisualGraphBlockedAtSharedIsShutdownOrLeaseLost(t *testing.T) {
   862		for name, cause := range map[string]error{"stop": nil, "lost lease": errLeaseLost} {
   863			t.Run(name, func(t *testing.T) {
   864				e := newVGEnv(t)
   865				lock := NewChildExclusion()
   866				e.sidecar.Exclusion = lock
   867				_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
   868				if err != nil {
   869					t.Fatal(err)
   870				}
   871				defer releaseExclusive()
   872				ctx, cancel := context.WithCancelCause(context.Background())
   873				before := e.ledger()
   874				type outcome struct {
   875					run VisualGraphRun
   876					err error
   877				}
   878				done := make(chan outcome, 1)
   879				go func() {
   880					run, err := e.run(ctx, acquireStep(), resultStep("ok", "", false))
   881					done <- outcome{run, err}
   882				}()
   883				select {
   884				case o := <-done:
   885					t.Fatalf("the build ran under the exclusive: %v", o.run.Outcome)
   886				case <-time.After(settle):
   887				}
   888				cancel(cause)
   889				var o outcome
   890				select {
   891				case o = <-done:
   892				case <-time.After(exclusionWait):
   893					t.Fatal("the build never returned")
   894				}
   895				want := VisualGraphShutdown
   896				if cause != nil {
   897					want = VisualGraphLeaseLost
   898				}
   899				wantOutcome(t, o.run, want)
   900				if lost := LeaseLost(ctx, o.err); lost != (cause != nil) || o.err == nil {
   901					t.Fatalf("err %v; lost lease %v", o.err, lost)
   902				}
   903				if o.run.Mutated || o.run.Wiped || !reflect.DeepEqual(e.ledger(), before) || e.lock.heldNow() {
   904					t.Fatalf("run %+v ledger %v, build lease held %v; want nothing written, no lease", o.run, e.ledger(), e.lock.heldNow())
   905				}
   906			})
   907		}
   908	}
   909	
   910	// E2 look-ahead blocked, then preempted: a look-ahead call blocked at shared
   911	// that a run's entry preempts returns preempted (rerun as the head); its slot
   912	// and grant are released.
   913	func TestALookaheadBlockedAtSharedReturnsPreempted(t *testing.T) {
   914		logs := observeLogs(t, zap.NewAtomicLevelAt(zap.InfoLevel))
   915		lock := NewChildExclusion()
   916		_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
   917		if err != nil {
   918			t.Fatal(err)
   919		}
   920		defer releaseExclusive()
   921		sidecar, runner, reg, other := preemptRun(t)
   922		real := entrySidecar(lock, newMemLocks(), visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
   923		var attempts atomic.Int32
   924		sidecar.canonical = func(ctx context.Context, i int) error {
   925			if i == 1 && attempts.Add(1) == 1 {
   926				// The look-ahead call: the real entry's shared take, blocked
   927				// behind the exclusive until the entry preempts it.
   928				_, err := real.Canonical(ctx, []byte(`{}`), visioncanonical.Expected{}, "")
   929				return err
   930			}
   931			return nil
   932		}
   933		out, err := runner.Run(context.Background(), testInput(), nil)
   934		if err != nil {
   935			t.Fatal(err)
   936		}
   937		if want := sequentialOutput(t, 2); !reflect.DeepEqual(out, want) {
   938			t.Fatalf("output %+v; want the sequential run's %+v", out, want)
   939		}
   940		if n := canonicalStarts(sidecar, 1); n != 2 || len(sidecar.timedOut) > 0 {
   941			t.Fatalf("range 1 started %d times, timed out %v; want the look-ahead and one rerun", n, sidecar.timedOut)
   942		}
   943		if held := lookaheadHeld(reg); len(held) > 0 {
   944			t.Fatalf("slots still held: %v", held)
   945		}
   946		if runs, calls := budgetState(runner.Children); runs != 1 || calls != 0 {
   947			t.Fatalf("budget runs %d, calls %d with the other run in; want 1, 0", runs, calls)
   948		}
   949		(*other)()
   950		if got := lookaheadSummary(t, logs)["preempted"]; got != int64(1) {
   951			t.Fatalf("preempted logged %v; want 1", got)
   952		}
   953		if shared, _, _ := lock.state(); shared != 0 {
   954			t.Fatalf("holders %d after the run; want 0", shared)
   955		}
   956	}
   957	
   958	// E2 run stopped while its look-ahead is blocked: the wait is on the
   959	// pool-derived context, so the stop ends it, ahead.stop() returns and the
   960	// slot is released.
   961	func TestARunStoppedWhileItsLookaheadIsBlockedReturns(t *testing.T) {
   962		lock := NewChildExclusion()
   963		_, releaseExclusive, err := lock.Exclusive(context.Background(), "large")
   964		if err != nil {
   965			t.Fatal(err)
   966		}
   967		defer releaseExclusive()
   968		reg := newMemLocks()
   969		sidecar := newPipe(t, 2, 2)
   970		runner := pipeRunner(sidecar, pipeStore(), reg.lock, 2, 1)
   971		real := entrySidecar(lock, newMemLocks(), visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
   972		ctx, cancel := context.WithCancel(context.Background())
   973		defer cancel()
   974		sidecar.canonical = func(ctx context.Context, i int) error {
   975			if i == 1 {
   976				_, err := real.Canonical(ctx, []byte(`{}`), visioncanonical.Expected{}, "")
   977				return err
   978			}
   979			return nil
   980		}
   981		sidecar.index = func(ctx context.Context, i int) error {
   982			if err := sidecar.await(ctx, "canonical 1"); err != nil {
   983				return err
   984			}
   985			cancel()
   986			return ctx.Err()
   987		}
   988		err = awaitRun(t, runAsync(runner, ctx))
   989		if !errors.Is(err, context.Canceled) || len(sidecar.timedOut) > 0 {
   990			t.Fatalf("err = %v, timed out %v; want the stop", err, sidecar.timedOut)
   991		}
   992		if held := lookaheadHeld(reg); len(held) > 0 {
   993			t.Fatalf("slots still held: %v", held)
   994		}
   995		if runs, calls := budgetState(runner.Children); runs != 0 || calls != 0 {
   996			t.Fatalf("budget runs %d, calls %d after the run; want 0, 0", runs, calls)
   997		}
   998		if shared, _, _ := lock.state(); shared != 0 {
   999			t.Fatalf("holders %d after the run; want 0", shared)
  1000		}
  1001	}
  1002	
  1003	// E2 two large runs: the second waits at the gate, not at the exclusion,
  1004	// which sees one owner at a time.
  1005	func TestTwoLargeRunsSerializeAtTheGate(t *testing.T) {
  1006		lowerLargeSource(t)
  1007		lock := NewChildExclusion()
  1008		reg := newMemLocks()
  1009		first, firstSidecar := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
  1010		firstSidecar.planHold, firstSidecar.planStarted = make(chan struct{}), make(chan struct{})
  1011		second, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
  1012		firstDone := runAsync(first, context.Background())
  1013		select {
  1014		case <-firstSidecar.planStarted:
  1015		case <-time.After(exclusionWait):
  1016			t.Fatal("the first run never reached its plan")
  1017		}
  1018		secondDone := runAsync(second, context.Background())
  1019		if !stillWaiting(doneOf(secondDone)) {
  1020			t.Fatal("the second large run ran beside the first")
  1021		}
  1022		if shared, exclusive, pending := lock.state(); shared != 0 || !exclusive || pending != 0 {
  1023			t.Fatalf("holders %d, exclusive %v, pending %d; want the first's exclusive alone, the second at the gate", shared, exclusive, pending)
  1024		}
  1025		close(firstSidecar.planHold)
  1026		if err := awaitRun(t, firstDone); err != nil {
  1027			t.Fatal(err)
  1028		}
  1029		if err := awaitRun(t, secondDone); err != nil {
  1030			t.Fatal(err)
  1031		}
  1032		events := reg.snapshot()
  1033		var acquires, releases []int
  1034		for i, e := range events {
  1035			switch e {
  1036			case "acquire " + LargeSourceLease:
  1037				acquires = append(acquires, i)
  1038			case "release " + LargeSourceLease:
  1039				releases = append(releases, i)
  1040			case "exclusive at gate acquire: true", "exclusive at gate release: true", "source exclusive: false":
  1041				t.Fatalf("events = %v; want each run's exclusive inside its own gate hold", events)
  1042			}
  1043		}
  1044		if len(acquires) != 2 || len(releases) != 2 || acquires[1] < releases[0] {
  1045			t.Fatalf("events = %v; want the second gate after the first's release", events)
  1046		}
  1047	}

exec
/bin/bash -lc "rtk codegraph callers 'Runner.Run' --file internal/ingestion/forkrun/runner.go --limit 100" in /home/jo/rf/ragflow_go-excl
 succeeded in 160ms:

Callers of "Runner.Run" (42):

method Runner::Run (go) — internal/ingestion/forkrun/runner.go:259
function    TestRunnerStopOrLostLeaseDuringTheGateWait
  internal/ingestion/forkrun/large_source_test.go:201

function    TestRunnerRefusesACustomPipelineFirst
  internal/ingestion/forkrun/runner_test.go:641, 650

function    TestRunnerAdmitsTheNonPDFSentinelForVision
  internal/ingestion/forkrun/vision_test.go:113, 126

function    TestRunnerReadsASmallSourceWithoutTheGate
  internal/ingestion/forkrun/large_source_test.go:115

function    TestAFailedRerunIsTheOrigin
  internal/ingestion/forkrun/budget_test.go:693

function    TestALookaheadBlockedAtSharedReturnsPreempted
  internal/ingestion/forkrun/exclusion_entries_test.go:933

function    TestGatedSourceRunsTodaysInterleaving
  internal/ingestion/forkrun/lookahead_test.go:398

function    TestRunHoldsExclusiveInsideTheGateAroundALargeSource
  internal/ingestion/forkrun/exclusion_entries_test.go:544

function    TestRunnerHoldsTheGateAroundALargeSource
  internal/ingestion/forkrun/large_source_test.go:133

function    TestAdmitModelsIsSharedByRunAndRequest
  internal/ingestion/forkrun/admit_test.go:149, 171

function    TestRunnerPurgesAPriorRunOnlyAfterAdmission
  internal/ingestion/forkrun/runner_test.go:562, 574

function    TestRunnerVisionRangesCarryTheVisionInputs
  internal/ingestion/forkrun/vision_test.go:57

function    TestEveryRunEntersTheChildBudget
  internal/ingestion/forkrun/budget_test.go:797

function    TestAnIndependentErrorRacingAPreemptIsTheOrigin
  internal/ingestion/forkrun/budget_test.go:719

function    TestManualReplayTheOracleRange
  internal/ingestion/forkrun/vision_replay_manual_test.go:426

function    TestRunnerRefusesTOCBeforeTheLedger
  internal/ingestion/forkrun/toc_test.go:293

function    TestRunnerRefusesVisionBeforeTheLedger
  internal/ingestion/forkrun/vision_test.go:223, 230

function    TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome
  internal/ingestion/forkrun/lookahead_test.go:667

function    TestRunnerTOCRangesCarryTheChatModel
  internal/ingestion/forkrun/toc_test.go:151

function    TestRunnerWaitsForTheGateThenProceeds
  internal/ingestion/forkrun/large_source_test.go:158

function    TestAnAdoptedLookaheadIsNeverPreempted
  internal/ingestion/forkrun/budget_test.go:751

function    TestAPreemptedLookaheadRerunsAsTheHead
  internal/ingestion/forkrun/budget_test.go:458

function    TestRunnerGateTimeoutIsBusyWithoutAWrite
  internal/ingestion/forkrun/large_source_test.go:180

function    TestARunLeavesTheBudgetAfterItsLookaheadIsReaped
  internal/ingestion/forkrun/budget_test.go:832

function    TestEntriesRefuseWithoutTheChildExclusion
  internal/ingestion/forkrun/exclusion_entries_test.go:306

function    TestTOCIndexRequestIsWhatTheSidecarReads
  internal/ingestion/forkrun/toc_test.go:107

function    TestManualRecordTheIndexedRun
  internal/ingestion/forkrun/record_manual_test.go:220

function    TestRunnerLostGateIsALostLeaseNotAStop
  internal/ingestion/forkrun/large_source_test.go:235

function    TestRunnerNonTOCRangesCarryNoChatModel
  internal/ingestion/forkrun/toc_test.go:182

function    TestLookaheadOffRunsTodaysInterleaving
  internal/ingestion/forkrun/lookahead_test.go:351

function    TestRunnerReportsSkippedRegionImages
  internal/ingestion/forkrun/runner_test.go:792

function    TestRunnerRefusesALargeSourceWithoutAGate
  internal/ingestion/forkrun/large_source_test.go:259

function    TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger
  internal/ingestion/forkrun/runner_test.go:621

function    TestRunnerNonVisionRangeCarriesNoVisionFields
  internal/ingestion/forkrun/vision_test.go:186

function    TestAPreemptionAtTheObjectWritesReruns
  internal/ingestion/forkrun/budget_test.go:508

function    TestALapsedSlotDoesNotEndTheCall
  internal/ingestion/forkrun/lookahead_test.go:570

function    TestVisionIndexRequestIsWhatTheSidecarReads
  internal/ingestion/forkrun/vision_test.go:155

function    TestACallFinishedBeforeThePreemptKeepsItsResult
  internal/ingestion/forkrun/budget_test.go:549

function    TestRunnerFinishesAnOpenPurge
  internal/ingestion/forkrun/runner_test.go:599

function    TestRunnerCloudModeRefusesWithoutAChatKeyBeforeAnyWork
  internal/ingestion/forkrun/toc_test.go:315, 326, 334, 341

function    runAsync
  internal/ingestion/forkrun/exclusion_entries_test.go:225

method      runForkDocument
  internal/ingestion/service/fork_document.go:249


mcp: serena/find_referencing_symbols started
mcp: serena/find_referencing_symbols (completed)
mcp: serena/find_referencing_symbols started
mcp: serena/find_referencing_symbols (completed)
exec
/bin/bash -lc "rtk proxy sed -n '402,430p' internal/ingestion/forkrun/vision_replay_manual_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	runner := &forkrun.Runner{
		Sidecar: replay,
		Store:   forkrun.SQLStore{DB: dao.DB, Objects: objects, SourceAddress: documentpkg.NewDocumentService().GetDocumentStorageAddress},
		Purger:  forkrun.EnginePurger{DB: dao.DB, Engine: docEngine, Objects: objects},
		Models: labModels{vision: forkrun.VisionModelResolver{DB: dao.DB, CatalogMaxTokens: catalog.MaxTokens},
			chat: forkrun.ChatModelResolver{DB: dao.DB, CatalogMaxTokens: catalog.MaxTokens}},
		ChatMode:           sidecar.ChatModel,
		ChatStubURL:        sidecar.ChatStubURL,
		LLMCache:           kvrocksLLMCache{},
		Provenance:         visioncanonical.Provenance{ForkCommit: head.SourceHead, ManifestSHA256: hex.EncodeToString(sum[:])},
		EmbeddingBatchSize: 16, DocBulkSize: 4,
		QdrantTextSparse: worker.QdrantSettings(sidecar.QdrantTextSparse),
	}

	// The run identity the oracle used, so the lab's ledger ids (and every field derived from them) equal
	// the oracle's task id by construction.
	generation := rec.RunIdentity.Generation
	task := &entity.IngestionTask{ID: rec.RunIdentity.IngestionTaskID, DocumentID: doc.ID, DatasetID: kb.ID, PipelineLogID: &generation}
	runCtx, release, err := forkrun.HoldRunLease(ctx, doc.ID, "vision-replay-"+rec.RunIdentity.TaskID)
	if err != nil {
		t.Fatalf("run lease: %v", err)
	}
	defer release()
	started := time.Now()
	out, err := runner.Run(runCtx, forkrun.Input{Task: task, Doc: &doc, KB: &kb, Tenant: &tenant}, nil)
	if err != nil {
		t.Fatalf("replay run: %v", err)
	}
	t.Logf("replayed %d range(s): %d chunks, %d tokens, %s", len(rec.Ranges), out.ChunkCount, out.TokenCount, time.Since(started).Round(time.Second))

exec
/bin/bash -lc "rtk proxy sed -n '80,103p' internal/ingestion/service/fork_visual_graph.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	prepare func(ctx context.Context, kb *entity.Knowledgebase) (forkrun.VisualGraphInput, error)
	cursor  string
}

// newVisualGraphSweep assembles the sweep from the fork runner: its sidecar
// builds, its store and models resolve the inputs.
func (e *Ingestor) newVisualGraphSweep() (*visualGraphSweep, error) {
	if e.deps.DB == nil || e.deps.Engine == nil {
		return nil, errors.New("fork visual graph: the database and the document engine are required")
	}
	runner, err := e.forkRunner()
	if err != nil {
		return nil, err
	}
	builder, ok := runner.Sidecar.(visualGraphBuilder)
	if !ok {
		return nil, errors.New("fork visual graph: the fork sidecar runs no visual-graph build")
	}
	return &visualGraphSweep{db: e.deps.DB, engine: e.deps.Engine, owner: e.id, builder: builder, prepare: runner.VisualGraphInput}, nil
}

// startForkVisualGraphSweep runs the visual-graph sweep at startup and then on
// its own ticker, only when ingestor.visual_graph_sweep is on.
func (e *Ingestor) startForkVisualGraphSweep() {

exec
/bin/bash -lc "rtk proxy sed -n '38,54p' internal/ingestion/service/fork_document.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func forkProfileOf(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error) {
	return dao.NewForkProfileDAO().Get(ctx, dao.DB, kbID)
}

// forkRunner builds the fork-profile runner once from the server
// configuration (rebase invariants L19-L21, L24).
func (e *Ingestor) forkRunner() (*forkrun.Runner, error) {
	e.forkOnce.Do(func() {
		if e.fork != nil {
			return
		}
		e.fork, e.forkErr = newForkRunner()
	})
	return e.fork, e.forkErr
}

func newForkRunner() (*forkrun.Runner, error) {

exec
/bin/bash -lc "rtk proxy sed -n '185,211p' internal/ingestion/forkrun/enrich.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
		ObjectExists: r.Store.ObjectExists,
		PutObject: func(ctx context.Context, bucket, key string, body []byte) error {
			if err := r.Store.RecordObject(ctx, docID, kbID, rowID, bucket, key); err != nil {
				return fmt.Errorf("inventory object %s/%s: %w", bucket, key, err)
			}
			return r.Store.PutObject(ctx, bucket, key, body)
		},
		GetObject: r.Store.GetObject}
	if vlm != nil {
		attempt.VLM = &forkindex.ChatModel{Name: vlm.LLMName, Mode: r.ChatMode, InputLimit: maxIndexRequest}
	}
	call, err := r.Enricher.Enrich(ctx, request, attempt)
	if call != nil {
		call.CapUsed = capUsed
	}
	return call, err
}

// effectiveVisionRef is the vision_retrieval_id of the fork's
// _effective_vision_parser_config (task_executor.py:427): the dataset's value
// when it is set, else the document's.
func effectiveVisionRef(parserConfig, kbParserConfig map[string]any) string {
	ref := parserConfig["vision_retrieval_id"]
	if kbRef, ok := kbParserConfig["vision_retrieval_id"]; ok && kbRef != nil {
		ref = kbRef
	}
	text, _ := ref.(string)

exec
/bin/bash -lc "rtk codegraph callees 'newForkRunner' --limit 100" in /home/jo/rf/ragflow_go-excl
 succeeded in 188ms:

Callees of "newForkRunner" (31):

function newForkRunner (go) — internal/ingestion/service/fork_document.go:54
function    GetStorageFactory
  internal/storage/storage_factory.go:40

function    LoadFactoryCatalog
  internal/ingestion/forkrun/factorycatalog.go:39

function    NewDocumentService
  internal/service/document/document.go:58

function    GetConfig
  internal/server/config.go:176

function    NewChildExclusion
  internal/ingestion/forkrun/exclusion.go:52

function    Get
  internal/engine/kvrocks/redis.go:224

function    NewSystemSettingsDAO
  internal/dao/system_settings.go:31

function    NewChildBudget
  internal/ingestion/forkrun/budget.go:38

function    NewTaskDAO
  internal/dao/task.go:32

function    ProcessLimits
  internal/ingestion/forkrun/sidecar.go:67

function    NewForkModels
  internal/ingestion/service/fork_document.go:148

function    Get
  internal/engine/global.go:105

method      Remove
  internal/storage/types.go:77

method      GetStorage
  internal/storage/storage_factory.go:143

method      Endpoint
  internal/server/config/doc_engine_config.go:94

method      GetQdrantConfig
  internal/server/config/doc_engine_config.go:141

method      NewLock
  internal/engine/kvrocks/redis.go:1004

method      GetForkSidecarConfig
  internal/server/config/fork_sidecar_config.go:910

method      Enabled
  internal/server/config/fork_sidecar_config.go:353

struct      ProcessSidecar [instantiates]
  internal/ingestion/forkrun/sidecar.go:136

struct      EnrichmentRows [instantiates]
  internal/ingestion/forkrun/enrichment.go:114

struct      Runner [instantiates, references]
  internal/ingestion/forkrun/runner.go:176

struct      EnginePurger [instantiates]
  internal/ingestion/forkrun/purge.go:48

struct      Provenance [instantiates]
  internal/visioncanonical/transport.go:47

struct      SQLStateStore [instantiates]
  internal/ingestion/forkindex/sql.go:18

struct      kvrocksLLMCache [instantiates]
  internal/ingestion/service/fork_document.go:177

struct      SQLStore [instantiates]
  internal/ingestion/forkrun/store.go:18

struct      SQLTaskCheckpoint [instantiates]
  internal/ingestion/forkindex/sql.go:48

struct      Command [instantiates]
  internal/visioncanonical/caller.go:22

method      GetDocumentStorageAddress [references]
  internal/service/document/document_crud.go:24

struct      QdrantSettings [references]
  internal/forkquery/worker/pool.go:52


mcp: serena/find_referencing_symbols started
mcp: serena/find_referencing_symbols (completed)
exec
/bin/bash -lc "rtk proxy sed -n '43,85p' internal/ingestion/forkrun/runner.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:

// Sidecar runs the three sidecar modes. The production implementation is
// ProcessSidecar; tests substitute recorded results. Canonical's workdir is
// the call's own Docling working directory (canonicalWorkdir), which the
// runner removes when the call returns.
type Sidecar interface {
	Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error)
	Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error)
	Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error)
}

// IndexAttempt is what the index stage may write for one range; the Indexer
// serves it through a forkindex gateway and fills GatewayURL.
type IndexAttempt struct {
	Collection, KBID, DocID, TaskID string
	DocEnabled                      bool
	// Status reads the document's status live when the fork's insert asks.
	Status  func(ctx context.Context) (string, error)
	Chunks  []json.RawMessage
	Objects [][2]string
	// Vision is nil for a range without vision.
	Vision *VisionAttempt
	// Chat is nil for a range that builds no TOC.
	Chat *ChatAttempt
	// SettingsGeneration is the dataset's settings generation the run read
	// with its configuration; CurrentGeneration reads the current one. The
	// index call compares them under the tenant lock (ErrSettingsChanged).
	SettingsGeneration int64
	CurrentGeneration  func(ctx context.Context) (int64, error)
}

// ChatAttempt is what the gateway admits of a range's TOC step: the tenant
// chat model (whose bare name binds the LLM cache key) and the shared cache's
// store, already namespaced by the chat mode inside the gateway.
type ChatAttempt struct {
	Model forkindex.ChatModel
	Get   func(ctx context.Context, key string) (string, error)
	Set   func(ctx context.Context, key, value string, ttl time.Duration) error
}

// LLMCache is the shared LLM answer cache (Kvrocks); a missing key reads as "".
type LLMCache interface {
	Get(ctx context.Context, key string) (string, error)

codex
The production paths preserve the required ordering, and I found no lock cycle or error-mapping defect. The 25 pins cover the design cells, but two assert an ordering the lock does not guarantee: a released waiter may run before the releasing goroutine logs its return. I’m finishing the constructor inventory and file/line references.
exec
/bin/bash -lc 'rtk git rev-parse --short HEAD' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
57a32a8a0

exec
/bin/bash -lc "rtk proxy sed -n '540,579p' internal/ingestion/forkrun/sidecar_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
}

// The gateway's cache refusals come back with the range's result, counted by
// reason, and the sidecar's reply is otherwise untouched.
func TestIndexReturnsTheGatewayCacheRefusals(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	upstream := httptest.NewServer(&recordingQdrant{upserted: make(chan struct{})})
	t.Cleanup(upstream.Close)
	sidecar := &ProcessSidecar{
		Exclusion: NewChildExclusion(),
		Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexCacheHelperProcess$"},
			Env: []string{"FORKRUN_INDEX_CACHE_HELPER=1"}},
		Limits: Limits{Index: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(), State: noState{}, Tasks: noTasks{},
		RemoveObj:      func(context.Context, string, string) error { return nil },
		CollectionLock: func(string, time.Duration) Lock { return &flakyLock{} },
		LockTTL:        time.Second, LockRenewEvery: 100 * time.Millisecond, StopTimeout: 5 * time.Second,
	}
	cache := newMemLLMCache()
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	chat := &visioncanonical.ChatModelConfig{Ref: "chat-model@default@F", LLMFactory: "F", LLMName: "chat-model", ModelType: "chat",
		APIBase: "http://chat-stub:8080", MaxTokens: 8192, Mode: "stub"}
	result, err := sidecar.Index(context.Background(), visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1",
		Scope: scope, Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1", ChatModelConfig: chat},
		IndexAttempt{CurrentGeneration: noSettingsChange, Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true, Chunks: []json.RawMessage{bytes.Clone(row)},
			Chat: &ChatAttempt{Model: forkindex.ChatModel{Name: "chat-model", Mode: "stub", InputLimit: maxIndexRequest}, Get: cache.Get, Set: cache.Set}})
	if err != nil {
		t.Fatal(err)
	}
	if result.CacheErrors == nil || *result.CacheErrors != 1 || !reflect.DeepEqual(result.CacheRefusals, map[string]int{forkindex.CacheModel: 1}) {
		t.Fatalf("cache errors %v, refusals %v; want the sidecar's count and the gateway's wrong-model refusal", result.CacheErrors, result.CacheRefusals)
	}
}

// TestForkIndexTOCHelperProcess is a fake index-mode sidecar with a chat model: it
// upserts the one row through the gateway, then (per FORKRUN_INDEX_TOC_HELPER) the
// fork's TOC copy of it, and reports the TOC the mode names.

exec
/bin/bash -lc "rtk proxy sed -n '820,835p' internal/ingestion/forkrun/vision_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
func TestVisionSettingsGate(t *testing.T) {
	snapshot := visionSettings().Map()
	exists := true
	status := http.StatusOK
	server := existsServer(t, func() (int, bool) { return status, exists })
	sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client()}
	run := func(rec *settingsRecord, snap map[string]string) error {
		return sidecar.visionSettingsGate(rec.attempt())(context.Background(), snap)
	}

	// No collection yet: the snapshot is recorded; a record a failed create
	// left behind is replaced.
	exists = false
	first := &settingsRecord{}
	if err := run(first, snapshot); err != nil || !reflect.DeepEqual(first.record, snapshot) {
		t.Fatalf("first create: err = %v, record = %v", err, first.record)

exec
/bin/bash -lc "rtk proxy sed -n '1,60p' internal/ingestion/forkrun/enrich.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"strings"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// EnrichBudget bounds one enrichment call: canonical_bootstrap.BUDGETS["enrich"]
// (3 h) with the index call's margin, so the sidecar's own deadline fires first.
const EnrichBudget = 3*time.Hour + time.Minute

// EnrichSidecar runs enrichment mode; ProcessSidecar implements it, tests
// substitute recorded calls.
type EnrichSidecar interface {
	Enrich(ctx context.Context, request visioncanonical.EnrichRequest, attempt EnrichAttempt) (*EnrichCall, error)
}

// EnrichAttempt is what the enrichment gateway admits for one row, before the
// document's point ids are read: the scope, the stamp's generation and version,
// the lane's model, the document's inventory, the dataset's vision collection
// (admitted only when it exists) and the store routes.
type EnrichAttempt struct {
	Collection, KBID, DocID, TaskID string
	Generation, ExpectedVersion     string
	// VLM is the lane's model, nil while the lane is off.
	VLM *forkindex.ChatModel
	// ObjectKeys are the document's inventoried objects.
	ObjectKeys [][2]string
	// VisionCollection is the dataset's vision collection name; the attempt
	// admits it when it exists, with the dataset's recorded settings.
	VisionCollection string
	Recorded         func(ctx context.Context) (map[string]string, error)
	Record           func(ctx context.Context, snapshot map[string]string) error
	// SettingsGeneration is the generation the parse read; CurrentGeneration
	// reads the current one (the settings fence).
	SettingsGeneration int64
	CurrentGeneration  func(ctx context.Context) (int64, error)
	// The gateway's enrichment routes (forkindex.Gateway).
	Document     func(ctx context.Context) (forkindex.EnrichmentDocument, error)
	WriteVersion func(ctx context.Context, version string) (int64, error)
	Decisions    forkindex.DecisionStore
	ObjectExists func(ctx context.Context, bucket, key string) (bool, error)
	PutObject    func(ctx context.Context, bucket, key string, body []byte) error
	GetObject    func(ctx context.Context, bucket, key string) ([]byte, error)
}

exec
/bin/bash -lc "rtk proxy sed -n '126,167p' internal/ingestion/service/fork_enrichment.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	terminal, err := e.runForkEnrichment(held, row, verdict)
	if err != nil {
		common.Error(fmt.Sprintf("run fork enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	}
	if terminal == nil {
		common.Info(fmt.Sprintf("fork enrichment row %s lost its run lease, leaving for redelivery", rowID))
		e.nackHandle(hb, handle, rowID)
		return
	}
	if err := rows.Finish(held, rowID, verdict, *terminal); err != nil {
		common.Error(fmt.Sprintf("finish fork enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	}
	if terminal.Progress != 1 {
		common.Warn("fork enrichment ended -1", zap.String("task_id", rowID), zap.String("doc_id", row.DocID),
			zap.String("cause", terminal.Cause), zap.String("message", terminal.Message))
	}
	e.ackHandle(hb, handle, rowID)
}

// runForkEnrichment runs a claimed row and classifies its end; nil is a run
// whose lease ended (no terminal row). An error is an infrastructure failure
// before the run (the runner or the document's context could not be loaded).
func (e *Ingestor) runForkEnrichment(held context.Context, row *entity.Task, verdict forkrun.EnrichmentVerdict) (*forkrun.EnrichmentTerminal, error) {
	runner, err := e.forkRunner()
	if err != nil {
		return nil, err
	}
	docCtx, err := taskpkg.LoadFromIngestionTask(held, e.deps.DB, &entity.IngestionTask{ID: row.ID, DocumentID: row.DocID})
	if err != nil {
		if held.Err() != nil {
			return nil, nil
		}
		return nil, err
	}
	start := time.Now()
	call, runErr := runner.Enrich(held, forkrun.EnrichInput{Row: row, Verdict: verdict, Doc: &docCtx.Doc, KB: &docCtx.KB, Tenant: &docCtx.Tenant})
	leaseEnded := held.Err() != nil || forkrun.LeaseLost(held, runErr) || (call != nil && forkrun.LeaseLost(held, call.Err))
	return forkrun.ClassifyEnrichment(leaseEnded, call, runErr, time.Since(start).Seconds()), nil

exec
/bin/bash -lc "rtk proxy sed -n '604,637p' internal/ingestion/forkrun/exclusion_entries_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	}
	ordinary := entrySidecar(lock, reg, visioncanonical.Command{Executable: "/nonexistent/sidecar"}, "http://qdrant.invalid")
	request := planInputs()
	request.Scope.DocID = "ordinary"
	ordinaryDone := make(chan error, 1)
	go func() {
		_, err := ordinary.Plan(context.Background(), request)
		reg.log("ordinary plan returned")
		ordinaryDone <- err
	}()
	if !stillWaiting(doneOf(ordinaryDone)) {
		t.Fatal("the ordinary plan ran beside the large run")
	}
	close(sidecar.planHold)
	if err := awaitRun(t, runDone); err != nil {
		t.Fatal(err)
	}
	reg.log("large run returned")
	select {
	case err := <-ordinaryDone:
		if err == nil || errors.Is(err, context.Canceled) {
			t.Fatalf("ordinary plan: %v; want the child's start failure", err)
		}
	case <-time.After(exclusionWait):
		t.Fatal("the ordinary plan never returned")
	}
	events := reg.snapshot()
	if large, ordinary := indexOf(events, "large run returned"), indexOf(events, "ordinary plan returned"); ordinary < large {
		t.Fatalf("events = %v; want the ordinary plan after the large run returned", events)
	}
	waits := logLines(logs, "fork profile: child waits for the exclusive large run")
	if len(waits) != 1 {
		t.Fatalf("wait lines %d; want one", len(waits))
	}

exec
/bin/bash -lc "rtk proxy sed -n '655,684p' internal/ingestion/forkrun/exclusion_entries_test.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	ordinary := entrySidecar(lock, reg, command, "http://qdrant.invalid")
	ordinaryCtx, stopOrdinary := context.WithCancel(context.Background())
	defer stopOrdinary()
	ordinaryDone := make(chan error, 1)
	request := planInputs()
	request.Scope.DocID = "ordinary"
	go func() {
		_, err := ordinary.Plan(ordinaryCtx, request)
		reg.log("ordinary plan returned")
		ordinaryDone <- err
	}()
	if !started(seen) {
		t.Fatal("the ordinary child never started")
	}
	runner, _ := exclusionRunner(t, lock, reg, &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)})
	runDone := runAsync(runner, context.Background())
	if !stillWaiting(doneOf(runDone)) || hasEvent(reg.snapshot(), "source exclusive: true") {
		t.Fatalf("the large run read its source beside a child: %v", reg.snapshot())
	}
	stopOrdinary()
	if err := awaitRun(t, runDone); err != nil {
		t.Fatal(err)
	}
	<-ordinaryDone
	events := reg.snapshot()
	if returned, read := indexOf(events, "ordinary plan returned"), indexOf(events, "source exclusive: true"); returned < 0 || read < returned {
		t.Fatalf("events = %v; want the child returned before the large run's read", events)
	}
	drain := logLines(logs, "fork profile: large run waits for children to return")
	if len(drain) != 1 {

codex
## Impact checked

Reviewed `ef377c8cc..57a32a8a0`. Used CodeGraph CLI **impact, callers, and callees** for every requested symbol, then checked interface dispatch with Serena `find_referencing_symbols` and source reads. CodeGraph missed `Run`’s optional-interface call to `Exclusive`; that edge was verified directly.

| Symbol | Callers/readers and effects checked |
|---|---|
| `ChildExclusion.Shared` | Five `ProcessSidecar` entries and lock tests; reads owner/pending state, adds/removes shared holders, waits and broadcasts. |
| `ChildExclusion.Exclusive` | `Runner.Run` through `ChildExclusion()` and lock tests; adds/removes pending writers, installs/releases owner context. |
| `ProcessSidecar.Plan` | `Runner.run`, backfill `queueSource`, recorded/replay wrappers and tests; calls shared → `CallPlan`. |
| `ProcessSidecar.Canonical` | `canonicalRange`, head/look-ahead execution, test wrappers; calls shared → `Call`. |
| `ProcessSidecar.Index` | `indexRange`, replay/test wrappers and direct tests; shared → vision lease → tenant lock → gateway/`CallIndex` → cleanup. |
| `ProcessSidecar.Enrich` | `Runner.Enrich`, direct tests; shared → inventory reads → tenant exclusive → gateway/`CallEnrich`. |
| `ProcessSidecar.VisualGraph` | Sweep builder interface and test environment; shared → gateway/`CallVisualGraph`, tenant acquisition callbacks, outcome classification and cleanup. |
| `Runner.Run` | Production `runForkDocument` and runner tests; gate → exclusive → `run`/source read, with errors passed through `leaseError`. |
| `newForkRunner` | `forkRunner`’s `sync.Once` and configuration test; constructs one process sidecar and exclusion, shared by `Sidecar`, `Enricher`, backfill planner and VG builder. |

Serena checks covered `Sidecar`, `Sidecar.Plan`, `EnrichSidecar`, `EnrichSidecar.Enrich`, `canonicalFunc`, and `ProcessSidecar` references, including test wrappers and callback paths.

**Every `ProcessSidecar` literal:** paths below are relative to `internal/`; grouped line numbers enumerate separate literals.

| Literal location | Exclusion status |
|---|---|
| `ingestion/service/fork_document.go:91` | Set; production ingestor. |
| `forkeval/abstain/wire.go:123`, `forkeval/abstain/wire_test.go:227`, `ingestion/forkrun/abstain_test.go:101` | Unset; abstain-only paths, outside the rule. |
| `ingestion/forkrun/exclusion_entries_test.go:76` | Parameterized; nil intentionally exercises refusal. |
| `ingestion/forkrun/enrich_test.go:413` | Set. |
| `ingestion/forkrun/failure_message_test.go:168` | Set. |
| `ingestion/forkrun/index_slots_test.go:273` | Set. |
| `ingestion/forkrun/lookahead_test.go:650,690` | Both set. |
| `ingestion/forkrun/plan_manual_test.go:39`, `record_manual_test.go:209` | Both set. |
| `ingestion/forkrun/sidecar_test.go:122,222,256,551,671` | All set. |
| `ingestion/forkrun/vision_test.go:612` | Set. |
| `ingestion/forkrun/visualgraph_test.go:446` | Set. |
| `ingestion/forkrun/vision_replay_manual_test.go:386` | Attempts to set it; constructor reference is broken—finding 1. |
| `ingestion/forkrun/toc_test.go:469` | Unset; gateway construction and request/attempt mismatch checks that return before shared acquisition. |
| `ingestion/forkrun/vision_test.go:825,880,894,967` | Unset; settings/gateway helpers only, no spawn entry reached. |

## Findings

1. **Medium — [vision_replay_manual_test.go:387](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/vision_replay_manual_test.go:387): The new constructor reference prevents the manual test package from compiling.**

   The file declares `package forkrun_test` and imports `ragflow/internal/ingestion/forkrun` normally, but calls `NewChildExclusion()` without `forkrun.`. The only declaration is in package `forkrun`.

   **Failure scenario:** selecting the manual tier compiles this file and encounters an undefined identifier, blocking all manual tests in this package before execution. Use `forkrun.NewChildExclusion()`.

   **VERIFIED:** package declaration, imports, declaration search, surrounding constructor and runner consumer read; compilation was unavailable for the environmental reason below.

2. **Medium — [exclusion_entries_test.go:632](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/exclusion_entries_test.go:632) and [exclusion_entries_test.go:681](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/exclusion_entries_test.go:681): Two ordering pins can reject correct exclusion because they compare events recorded after ownership was released.**

   `TestAnOrdinaryChildWaitsForTheLargeRun` records `"large run returned"` only after receiving the runner’s result. Exclusive has already been released, so the ordinary plan can finish and log first. Conversely, `TestTheLargeRunWaitsForAnInFlightChild` records `"ordinary plan returned"` after `Plan` releases shared, allowing the large run’s source-read event to precede that log.

   **Failure scenario:** the scheduler pauses the releasing goroutine immediately after broadcasting/unlocking; the awakened waiter proceeds first, and either assertion fails despite correct exclusion. Assert ownership and child completion at the protected boundary instead of ordering these later logs.

   **VERIFIED:** both assertions, logging sites, release defers and lock broadcasts read. This is a synchronization defect established from the code; no load reproduction was run.

## Answers to the review questions

1. **Spawn coverage:** all five ingestor spawn entries acquire shared before their inner Kvrocks leases. Shared’s release defer is registered first and therefore runs last. The production construction and interface consumers use the same exclusion instance.

2. **Exclusive lifetime:** `Run` acquires exclusive after `holdLargeSource`, before `r.run` reaches `SourceBytes`. Its defer releases exclusive before the gate on success and every subsequent error return.

3. **Deadlock:** no cycle found. An exclusive waiter holds the run lease and gate; existing shared holders need neither. Shared waits hold no vision or tenant lease. Large runs disable look-ahead, and child-budget entry does not wait for grants to drain.

4. **Error consumers:** mappings checked clean. Lost leases remain distinguishable through `leaseError` and `runTask`; cancellation reaches STOPPED/shutdown handling. `ResolveMarker` leaves interrupted attempts uncounted. Look-ahead receives both cancellation and the preemption cause. VG shared-wait errors become `lease_lost` or `shutdown`.

5. **Pins:** the 25 substantive tests cover the design cells, including all five real entries, owner-token passage, writer preference, cancellation cleanup, backfill, VG, preemption and gate serialization. They are **not all timing-robust**, as finding 2 demonstrates. Several additional pins use a 100 ms settling interval without confirming waiter arrival, so that interval alone does not prove the intended interleaving occurred.

Validation attempted: `rtk bash build.sh --test ./internal/ingestion/forkrun/...`. It stopped before compilation with `office_oxide native library not found`; the tokenizer-resource download also failed DNS resolution. No test pass or mutation-test result is claimed.

Automatic approval review rejected the requested test retry outside the sandbox with `approval request failed`; it supplied no further reason.

**Verdict: SHIP WITH FIXES.**
tokens used
168,371
## Impact checked

Reviewed `ef377c8cc..57a32a8a0`. Used CodeGraph CLI **impact, callers, and callees** for every requested symbol, then checked interface dispatch with Serena `find_referencing_symbols` and source reads. CodeGraph missed `Run`’s optional-interface call to `Exclusive`; that edge was verified directly.

| Symbol | Callers/readers and effects checked |
|---|---|
| `ChildExclusion.Shared` | Five `ProcessSidecar` entries and lock tests; reads owner/pending state, adds/removes shared holders, waits and broadcasts. |
| `ChildExclusion.Exclusive` | `Runner.Run` through `ChildExclusion()` and lock tests; adds/removes pending writers, installs/releases owner context. |
| `ProcessSidecar.Plan` | `Runner.run`, backfill `queueSource`, recorded/replay wrappers and tests; calls shared → `CallPlan`. |
| `ProcessSidecar.Canonical` | `canonicalRange`, head/look-ahead execution, test wrappers; calls shared → `Call`. |
| `ProcessSidecar.Index` | `indexRange`, replay/test wrappers and direct tests; shared → vision lease → tenant lock → gateway/`CallIndex` → cleanup. |
| `ProcessSidecar.Enrich` | `Runner.Enrich`, direct tests; shared → inventory reads → tenant exclusive → gateway/`CallEnrich`. |
| `ProcessSidecar.VisualGraph` | Sweep builder interface and test environment; shared → gateway/`CallVisualGraph`, tenant acquisition callbacks, outcome classification and cleanup. |
| `Runner.Run` | Production `runForkDocument` and runner tests; gate → exclusive → `run`/source read, with errors passed through `leaseError`. |
| `newForkRunner` | `forkRunner`’s `sync.Once` and configuration test; constructs one process sidecar and exclusion, shared by `Sidecar`, `Enricher`, backfill planner and VG builder. |

Serena checks covered `Sidecar`, `Sidecar.Plan`, `EnrichSidecar`, `EnrichSidecar.Enrich`, `canonicalFunc`, and `ProcessSidecar` references, including test wrappers and callback paths.

**Every `ProcessSidecar` literal:** paths below are relative to `internal/`; grouped line numbers enumerate separate literals.

| Literal location | Exclusion status |
|---|---|
| `ingestion/service/fork_document.go:91` | Set; production ingestor. |
| `forkeval/abstain/wire.go:123`, `forkeval/abstain/wire_test.go:227`, `ingestion/forkrun/abstain_test.go:101` | Unset; abstain-only paths, outside the rule. |
| `ingestion/forkrun/exclusion_entries_test.go:76` | Parameterized; nil intentionally exercises refusal. |
| `ingestion/forkrun/enrich_test.go:413` | Set. |
| `ingestion/forkrun/failure_message_test.go:168` | Set. |
| `ingestion/forkrun/index_slots_test.go:273` | Set. |
| `ingestion/forkrun/lookahead_test.go:650,690` | Both set. |
| `ingestion/forkrun/plan_manual_test.go:39`, `record_manual_test.go:209` | Both set. |
| `ingestion/forkrun/sidecar_test.go:122,222,256,551,671` | All set. |
| `ingestion/forkrun/vision_test.go:612` | Set. |
| `ingestion/forkrun/visualgraph_test.go:446` | Set. |
| `ingestion/forkrun/vision_replay_manual_test.go:386` | Attempts to set it; constructor reference is broken—finding 1. |
| `ingestion/forkrun/toc_test.go:469` | Unset; gateway construction and request/attempt mismatch checks that return before shared acquisition. |
| `ingestion/forkrun/vision_test.go:825,880,894,967` | Unset; settings/gateway helpers only, no spawn entry reached. |

## Findings

1. **Medium — [vision_replay_manual_test.go:387](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/vision_replay_manual_test.go:387): The new constructor reference prevents the manual test package from compiling.**

   The file declares `package forkrun_test` and imports `ragflow/internal/ingestion/forkrun` normally, but calls `NewChildExclusion()` without `forkrun.`. The only declaration is in package `forkrun`.

   **Failure scenario:** selecting the manual tier compiles this file and encounters an undefined identifier, blocking all manual tests in this package before execution. Use `forkrun.NewChildExclusion()`.

   **VERIFIED:** package declaration, imports, declaration search, surrounding constructor and runner consumer read; compilation was unavailable for the environmental reason below.

2. **Medium — [exclusion_entries_test.go:632](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/exclusion_entries_test.go:632) and [exclusion_entries_test.go:681](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/exclusion_entries_test.go:681): Two ordering pins can reject correct exclusion because they compare events recorded after ownership was released.**

   `TestAnOrdinaryChildWaitsForTheLargeRun` records `"large run returned"` only after receiving the runner’s result. Exclusive has already been released, so the ordinary plan can finish and log first. Conversely, `TestTheLargeRunWaitsForAnInFlightChild` records `"ordinary plan returned"` after `Plan` releases shared, allowing the large run’s source-read event to precede that log.

   **Failure scenario:** the scheduler pauses the releasing goroutine immediately after broadcasting/unlocking; the awakened waiter proceeds first, and either assertion fails despite correct exclusion. Assert ownership and child completion at the protected boundary instead of ordering these later logs.

   **VERIFIED:** both assertions, logging sites, release defers and lock broadcasts read. This is a synchronization defect established from the code; no load reproduction was run.

## Answers to the review questions

1. **Spawn coverage:** all five ingestor spawn entries acquire shared before their inner Kvrocks leases. Shared’s release defer is registered first and therefore runs last. The production construction and interface consumers use the same exclusion instance.

2. **Exclusive lifetime:** `Run` acquires exclusive after `holdLargeSource`, before `r.run` reaches `SourceBytes`. Its defer releases exclusive before the gate on success and every subsequent error return.

3. **Deadlock:** no cycle found. An exclusive waiter holds the run lease and gate; existing shared holders need neither. Shared waits hold no vision or tenant lease. Large runs disable look-ahead, and child-budget entry does not wait for grants to drain.

4. **Error consumers:** mappings checked clean. Lost leases remain distinguishable through `leaseError` and `runTask`; cancellation reaches STOPPED/shutdown handling. `ResolveMarker` leaves interrupted attempts uncounted. Look-ahead receives both cancellation and the preemption cause. VG shared-wait errors become `lease_lost` or `shutdown`.

5. **Pins:** the 25 substantive tests cover the design cells, including all five real entries, owner-token passage, writer preference, cancellation cleanup, backfill, VG, preemption and gate serialization. They are **not all timing-robust**, as finding 2 demonstrates. Several additional pins use a 100 ms settling interval without confirming waiter arrival, so that interval alone does not prove the intended interleaving occurred.

Validation attempted: `rtk bash build.sh --test ./internal/ingestion/forkrun/...`. It stopped before compilation with `office_oxide native library not found`; the tokenizer-resource download also failed DNS resolution. No test pass or mutation-test result is claimed.

Automatic approval review rejected the requested test retry outside the sandbox with `approval request failed`; it supplied no further reason.

**Verdict: SHIP WITH FIXES.**
exit 0
