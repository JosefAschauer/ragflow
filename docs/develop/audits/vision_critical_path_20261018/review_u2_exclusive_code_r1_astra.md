Reading additional input from stdin...
OpenAI Codex v0.165.0
--------
workdir: /home/jo/rf/ragflow_go-excl
model: gpt-6-astra
provider: openai
approval: on-request
sandbox: read-only
reasoning effort: medium
reasoning summaries: none
session id: 01a1cbaf-96ee-7240-a126-5c3d35723153
--------
user
You are reviewing concurrency code in /home/jo/rf/ragflow_go-excl (a git worktree of the ragflow_go lab, branch lab/u2-exclusive). One narrow pass, REAL defects only. TIER: complex.

SCOPE: internal/ingestion/forkrun/exclusion.go (new, E1) and its wiring (E2) in internal/ingestion/forkrun/sidecar.go (ProcessSidecar.Plan/Canonical/Index), enrich.go (Enrich), visualgraph.go (VisualGraph) and runner.go (Runner.Run), commit range ef377c8cc..HEAD restricted to those files. Do not review docs or test style.

The lock: a process-local reader/writer exclusion with writer preference, context-aware waits (a mutex plus a broadcast channel replaced on every state change), an owner token on the context returned by Exclusive under which a Shared take passes, and a wait error that is context.Cause(ctx) alone for a lost lease (errLeaseLost) and otherwise ctx.Err() with the cause in the chain. Lock order in the ingestor: run lease -> large-source gate -> [look-ahead budget grant, look-ahead slot] -> child exclusion (exclusive for a large Run, shared for every spawn) -> vision runtime lease -> tenant lock.

Three questions only, each answered with file:line evidence and a concrete interleaving:
1. Lock order and deadlock: is there any interleaving in which a goroutine holding shared waits on something held by a goroutine waiting for exclusive (or the reverse), including the look-ahead path (lookahead.go fill/start/stop, budget.go enter/tryAhead) and the VisualGraph path (vgLease)? Is shared ever taken under the vision lease or the tenant lock?
2. Cancellation: can a cancelled Shared or Exclusive wait leave state behind (a holder, a pending entry, a lost broadcast) so that a later take blocks forever or passes wrongly? Check the select race between the broadcast channel and ctx.Done, the sync.OnceFunc releases, and the owner token after release (a stale token must not pass).
3. Writer preference clearing: after a pending exclusive is cancelled, does every blocked shared waiter wake and proceed? Can two pending exclusives (same or different doc ids, dropPending by doc id) corrupt the pending list?

Report format: "## Impact checked" (codegraph callers of each changed symbol), then findings with severity, file:line, one-sentence defect, interleaving, VERIFIED or SUSPECTED; verdict SHIP / SHIP WITH FIXES / DO NOT SHIP.
warning: Codex is ignoring 2 unrecognized configuration settings. Check for typos or deprecated settings.
  requirements (enterprise-managed requirements Baseline (4c556baf-6bf4-42d7-934c-8eda7d8622c0)): `sandbox_workspace_write` is ignored.
  user (/home/jo/.codex/config.toml): `features.rmcp_client` is ignored.
warning: Configured value for `approval_policy` is disallowed by requirements; falling back to required value OnRequest. Details: invalid value for `approval_policy`: `Never` is not in the allowed set [OnRequest] (set by enterprise-managed requirements Baseline (4c556baf-6bf4-42d7-934c-8eda7d8622c0))
warning: Codex is ignoring 2 unrecognized configuration settings. Check for typos or deprecated settings.
  requirements (enterprise-managed requirements Baseline (4c556baf-6bf4-42d7-934c-8eda7d8622c0)): `sandbox_workspace_write` is ignored.
  user (/home/jo/.codex/config.toml): `features.rmcp_client` is ignored.
warning: Under-development features enabled: context_management. Under-development features are incomplete and may behave unpredictably. To suppress this warning, set `suppress_unstable_features_warning = true` in /home/jo/.codex/config.toml.
codex
I’ll trace the changed lock and its callers, then check the look-ahead and VisualGraph paths for concrete deadlock or cancellation interleavings. This is a read-only review; I’ll report only defects supported by the code.

exec
/bin/bash -lc 'rtk proxy cat /home/jo/.codex/skills/graphify/SKILL.md' in /home/jo/rf/ragflow_go-excl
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
/bin/bash -lc "rtk proxy rg -n 'exclusion|lab/u2|forkrun' /home/jo/.codex/memories/MEMORY.md" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
174:- `rag/svr/task_executor.py` forwards all six companion fields only for canonical `VISION_SCOPE_REGION` units with their own `img_id`; page units and structural children cannot inherit parent companions. Native-page exclusion requires positive native proof: unknown, unlocated, malformed, or mixed geometry remains vision-eligible. [Task 3]

exec
/bin/bash -lc 'rtk proxy ls -d .codegraph graphify-out AGENTS.md internal/AGENTS.md internal/ingestion/AGENTS.md internal/ingestion/forkrun/AGENTS.md' in /home/jo/rf/ragflow_go-excl
 exited 2 in 0ms:
/usr/bin/ls: cannot access 'graphify-out': No such file or directory
/usr/bin/ls: cannot access 'internal/AGENTS.md': No such file or directory
/usr/bin/ls: cannot access 'internal/ingestion/AGENTS.md': No such file or directory
/usr/bin/ls: cannot access 'internal/ingestion/forkrun/AGENTS.md': No such file or directory
.codegraph
AGENTS.md

exec
/bin/bash -lc 'rtk git diff ef377c8cc..HEAD -- internal/ingestion/forkrun/exclusion.go internal/ingestion/forkrun/sidecar.go internal/ingestion/forkrun/enrich.go internal/ingestion/forkrun/visualgraph.go internal/ingestion/forkrun/runner.go' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
internal/ingestion/forkrun/enrich.go      |   9 +-
 internal/ingestion/forkrun/exclusion.go   | 179 ++++++++++++++++++++++++++++++
 internal/ingestion/forkrun/runner.go      |  17 ++-
 internal/ingestion/forkrun/sidecar.go     |  29 ++++-
 internal/ingestion/forkrun/visualgraph.go |  16 ++-
 5 files changed, 245 insertions(+), 5 deletions(-)

Changes:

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

internal/ingestion/forkrun/exclusion.go
  @@ -0,0 +1,179 @@
  +package forkrun
  +
  +import (
  +	"context"
  +	"errors"
  +	"fmt"
  +	"sync"
  +	"time"
  +
  +	"go.uber.org/zap"
  +
  +	"ragflow/internal/common"
  +)
  +
  +// ChildExclusion is the ingestor's process-local exclusion over its sidecar
  +// children (operator decision 2026-11-11, "exclusive now, adaptive later":
  +// a large document's parse run is exclusive, no other child of the process
  +// overlaps its source read or its own children). One per process, on the
  +// one ProcessSidecar: every spawn entry (Plan, Canonical, Index, Enrich,
  +// VisualGraph) holds it shared around its child, before any Kvrocks lease,
  +// and Runner.Run holds it exclusive around a document above largeSource,
  +// after the large-source gate and before the source read (rebase invariant
  +// L26). A pending exclusive blocks new shared takes, so the children in
  +// flight drain and the large run starts next; a cancelled pending exclusive
  +// clears that preference at once. The large run's own children pass under
  +// the owner its context carries. A wait ends with the caller's context: a
  +// lost lease is errLeaseLost alone (never a user stop), any other end keeps
  +// the context error with its cause.
  +type ChildExclusion struct {
  +	mu sync.Mutex
  +	// changed is closed and replaced on every state change; waiters block on
  +	// the channel they read under mu.
  +	changed chan struct{}
  +	holders []*childHolder
  +	owner   *exclusiveOwner
  +	// pending are the documents whose exclusive take is waiting.
  +	pending []string
  +}
  +
  +type childHolder struct{ kind, docID string }
  +
  +// exclusiveOwner identifies one exclusive hold; the context Exclusive returns
  +// carries it, and a shared take under it passes while that hold lasts.
  +type exclusiveOwner struct{ docID string }
  +
  +type exclusiveOwnerKey struct{}
  +
  +// errNoChildExclusion is a spawn entry, or a large document's run, on a
  +// sidecar without the exclusion.
  +var errNoChildExclusion = errors.New("fork profile: no child exclusion is configured")
  +
  +func NewChildExclusion() *ChildExclusion {
  +	return &ChildExclusion{changed: make(chan struct{})}
  +}
  +
  +// Shared holds the exclusion shared for one child of kind for docID, from
  +// before the child starts until release; a take under the current owner's
  +// context passes at once.
  +func (e *ChildExclusion) Shared(ctx context.Context, kind, docID string) (func(), error) {
  +	if e == nil {
  +		return nil, errNoChildExclusion
  +	}
  +	e.mu.Lock()
  +	defer e.mu.Unlock()
  +	if owner, _ := ctx.Value(exclusiveOwnerKey{}).(*exclusiveOwner); owner != nil && owner == e.owner {
  +		return func() {}, nil
  +	}
  +	var since time.Time
  +	for e.owner != nil || len(e.pending) > 0 {
  +		if since.IsZero() {
  +			since = time.Now()
  +			common.Info("fork profile: child waits for the exclusive large run", zap.String("doc_id", docID),
  +				zap.String("kind", kind), zap.String("large_doc_id", e.largeDocID()))
  +		}
  +		if err := e.wait(ctx); err != nil {
  +			return nil, err
  +		}
  +	}
  +	if !since.IsZero() {
  +		common.Info("fork profile: child waited for the exclusive large run", zap.String("doc_id", docID),
  +			zap.String("kind", kind), zap.Float64("wait_seconds", time.Since(since).Seconds()))
  +	}
  +	holder := &childHolder{kind: kind, docID: docID}
  +	e.holders = append(e.holders, holder)
  +	return sync.OnceFunc(func() {
  +		e.mu.Lock()
  +		defer e.mu.Unlock()
  +		for i, h := range e.holders {
  +			if h == holder {
  +				e.holders = append(e.holders[:i], e.holders[i+1:]...)
  +				break
  +			}
  +		}
  +		e.broadcast()
  +	}), nil
  +}
  +
  +// Exclusive holds the exclusion exclusive for docID's run once every shared
  +// holder released, blocking new shared takes meanwhile. The returned context
  +// carries the owner: a shared take under it passes.
  ... (79 lines truncated)
  +179 -0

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
[full diff: rtk git diff --no-compact]

mcp: codegraph/codegraph_explore started
mcp: codegraph/codegraph_explore (completed)
exec
/bin/bash -lc 'rtk git status --short' in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
?? .codegraph/
?? .serena/
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
mcp: headroom/headroom_read started
mcp: headroom/headroom_read (completed)
codex
The mutex and broadcast handling look consistent, and removing one pending entry by document ID preserves the count even for duplicate IDs. I’m checking a cancellation race where a broadcast can win over `ctx.Done()`, along with whether any caller can turn that successful take into a leaked hold.

mcp: codegraph/codegraph_explore started
mcp: codegraph/codegraph_explore (completed)
exec
/bin/bash -lc "rtk proxy sed -n '1,250p' internal/ingestion/forkrun/budget.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
package forkrun

import (
	"context"
	"errors"
	"sync"
)

// errPreempted is the cause a run's entry cancels a look-ahead call with when
// the process is over its child budget; the range reruns as the head.
var errPreempted = errors.New("fork canonical look-ahead preempted by a run's entry")

// ChildBudget bounds the GPU children of one ingestor process
// (fork_sidecar.canonical_lookahead_children, B; p5_lookahead_gpu_bound_design.md
// v3): every fork run counts one (its head canonical or index call, in turn),
// every look-ahead canonical call in flight one more. A look-ahead starts only
// within B; a run always enters, and an entry over B cancels the newest
// look-ahead calls not yet cancelled. A cancelled call stays counted until it
// returned (its child reaped). Its mutex is a leaf: under it only counters,
// the list and non-blocking cancels; a.mu may be held when it is taken, never
// the reverse (rebase invariant L26).
type ChildBudget struct {
	mu    sync.Mutex
	limit int
	runs  int
	// calls are the look-ahead calls in flight, newest last.
	calls []*budgetCall
}

// budgetCall is one look-ahead call's place in the budget.
type budgetCall struct {
	budget    *ChildBudget
	cancel    context.CancelCauseFunc
	cancelled bool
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
/bin/bash -lc "rtk proxy sed -n '259,445p' internal/ingestion/forkrun/runner.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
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

exec
/bin/bash -lc "rtk proxy sed -n '212,345p' internal/ingestion/forkrun/sidecar.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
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
	if compErr := gateway.Compensate(stopCtx); compErr != nil {
		return nil, errors.Join(callErr, fmt.Errorf("compensate: %w", compErr))
	}
	return nil, callErr
}

exec
/bin/bash -lc "rtk proxy sed -n '237,380p' internal/ingestion/forkrun/enrich.go" in /home/jo/rf/ragflow_go-excl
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
	var ids []string
	var offset any
	for {
		page, err := client.ScrollPoints(ctx, collection, scope, qdrant.ScrollOptions{Offset: offset, Limit: 256,
			PayloadFields: []string{"id", "artifact_group_kind", "compile_kwd"}})
		if err != nil {
			return nil, err
		}
		for _, point := range page.Points {
			if text && (truthyPayload(point.Payload["artifact_group_kind"]) || truthyPayload(point.Payload["compile_kwd"])) {
				continue
			}
			id, ok := point.Payload["id"].(string)
			if !ok || id == "" {
				return nil, fmt.Errorf("point %v of document %s has no payload id", point.ID, scope.DocID)
			}
			ids = append(ids, id)
		}
		if page.NextOffset == nil {
			return ids, nil
		}
		if len(page.Points) == 0 || fmt.Sprint(page.NextOffset) == fmt.Sprint(offset) {
			return nil, errors.New("nonadvancing Qdrant scroll cursor")
		}
		offset = page.NextOffset
	}
}

// truthyPayload is Python truthiness for a payload value: the fork's
// belt-and-suspenders skip (`if chunk.get("artifact_group_kind") or
// chunk.get("compile_kwd")`).
func truthyPayload(value any) bool {
	switch v := value.(type) {
	case nil:
		return false
	case string:
		return v != ""
	case bool:

exec
/bin/bash -lc "rtk proxy sed -n '202,283p' internal/ingestion/forkrun/visualgraph.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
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

exec
/bin/bash -lc "rtk proxy sed -n '300,440p' internal/ingestion/forkrun/visualgraph.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
	case callErr != nil:
		errs = append(errs, fmt.Errorf("visual graph call: %w", callErr))
	case run.Result != nil && run.Result.Status != visioncanonical.VisualGraphOK:
		errs = append(errs, fmt.Errorf("visual graph build failed: %s", run.Result.Error))
	}
	if run.Refusal != nil {
		errs = append(errs, fmt.Errorf("gateway refusal: %w", run.Refusal))
	}
	if run.Backend != "" {
		errs = append(errs, errors.New("gateway backend failure: "+run.Backend))
	}
	if stopErr != nil {
		errs = append(errs, fmt.Errorf("stop gateway: %w", stopErr))
	}
	if len(errs) == 0 {
		return errors.New("visual graph build failed")
	}
	return errors.Join(errs...)
}

// vgLease answers the fork's build lease from the tenant collection lock.
// The lock is held exclusive. The wait is bound to the acquire() request (and
// the build lease); the hold to the build lease's context (R3-3), renewed
// until release.
type vgLease struct {
	build context.Context
	lock  SlotLock
	fence func(held context.Context) error

	mu        sync.Mutex
	acquiring bool
	held      context.Context
	release   func()
	released  bool
	wasLost   bool
	sent      forkindex.VisualGraphLeaseRefusal
}

// acquire waits for the collection lock within ctx (at most IndexBudget, and
// no longer than the build lease), then checks the settings fence under it.
// A wait that ends without the lock is "contended"; a moved settings
// generation releases the lock and is "settings". A lock already held answers
// held.
func (l *vgLease) acquire(ctx context.Context) (forkindex.VisualGraphLeaseRefusal, error) {
	l.mu.Lock()
	switch {
	case l.aliveLocked():
		l.mu.Unlock()
		return "", nil
	case l.acquiring:
		l.mu.Unlock()
		return "", errors.New("visual graph: a second acquire while one waits")
	case l.build.Err() != nil:
		l.mu.Unlock()
		return "", fmt.Errorf("visual graph: the build lease ended: %w", context.Cause(l.build))
	}
	l.acquiring = true
	l.mu.Unlock()
	defer func() {
		l.mu.Lock()
		l.acquiring = false
		l.mu.Unlock()
	}()
	waitCtx, cancel := context.WithTimeout(ctx, IndexBudget)
	defer cancel()
	stop := context.AfterFunc(l.build, cancel)
	defer stop()
	held, release, err := l.lock.exclusiveSplit(waitCtx, l.build)
	if err != nil {
		timedOut := errors.Is(waitCtx.Err(), context.DeadlineExceeded) && ctx.Err() == nil && l.build.Err() == nil
		if errors.Is(err, ErrLeaseUnavailable) || timedOut {
			return l.refuse(forkindex.VisualGraphLeaseContended), nil
		}
		return "", fmt.Errorf("collection lock: %w", err)
	}
	if err := l.fence(held); err != nil {
		release()
		if errors.Is(err, ErrSettingsChanged) {
			return l.refuse(forkindex.VisualGraphLeaseSettings), nil
		}
		return "", err
	}
	l.mu.Lock()
	if l.held != nil && errors.Is(context.Cause(l.held), errLeaseLost) {
		l.wasLost = true
	}
	l.held, l.release, l.released = held, release, false
	l.mu.Unlock()
	return "", nil
}

func (l *vgLease) refuse(reason forkindex.VisualGraphLeaseRefusal) forkindex.VisualGraphLeaseRefusal {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.sent = reason
	return reason
}

// refusal is the 409 reason acquire() last sent ("" when none).
func (l *vgLease) refusal() forkindex.VisualGraphLeaseRefusal {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.sent
}

// alive reports whether the collection lock is held, its hold alive and the
// build lease alive: the stand-in's owned() and extend(), and the gateway's
// admission of mutations.
func (l *vgLease) alive() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.aliveLocked()
}

func (l *vgLease) aliveLocked() bool {
	return l.held != nil && !l.released && l.held.Err() == nil && l.build.Err() == nil
}

// lost reports whether a hold of the collection lock ended because its
// renewal failed.
func (l *vgLease) lost() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.wasLost || (l.held != nil && errors.Is(context.Cause(l.held), errLeaseLost))
}

// releaseHold releases the collection lock; idempotent.
func (l *vgLease) releaseHold() {
	l.mu.Lock()
	release := l.release
	if release == nil || l.released {
		l.mu.Unlock()
		return
	}
	l.released = true
	l.mu.Unlock()
	release()
}

// vgFence is the build-mutation fence (unit plan D-g, VG design §10.1 rows 1
// and 4): no purge pending, then the dataset's fence lock (vgBuildFenceWait),

exec
/bin/bash -lc "rtk proxy awk 'NR>=212 && NR<=260 {print NR \":\" "'$0}'"' internal/ingestion/forkrun/sidecar.go" in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk proxy awk 'NR>=259 && NR<=440 {print NR \":\" "'$0}'"' internal/ingestion/forkrun/runner.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
212:	releaseShared, err := p.Exclusion.Shared(ctx, "index", attempt.DocID)
213:	if err != nil {
214:		return nil, err
215:	}
216:	defer releaseShared()
217:	runCtx := ctx
218:	if vision != nil {
219:		if p.VisionLock == nil {
220:			return nil, errors.New("index: no vision runtime lease is configured")
221:		}
222:		visionLease := SlotLock{Key: VisionRuntimeLease, Locks: p.VisionLock, Wait: VisionWait, TTL: p.LockTTL, RenewEvery: p.LockRenewEvery}
223:		leased, releaseVision, err := visionLease.Shared(ctx, max(p.VisionSlots, 1))
224:		if errors.Is(err, ErrLeaseUnavailable) {
225:			return nil, ErrVisionRuntimeBusy
226:		}
227:		if err != nil {
228:			return nil, fmt.Errorf("vision runtime lease: %w", err)
229:		}
230:		defer releaseVision()
231:		runCtx = leased
232:		// Under the lease (a waiting range touches nothing) and before the
233:		// tenant lock, any write or any render. A run whose settings changed
234:		// after it read them fails as such, not as the mismatch its stale
235:		// settings would meet; the fence is checked again under the tenant
236:		// lock.
237:		if err := checkSettingsGeneration(runCtx, attempt); err != nil {
238:			return nil, leaseError(runCtx, err)
239:		}
240:		if err := p.earlySettingsCheck(runCtx, vision); err != nil {
241:			// A change committed after the check above shows as a mismatch:
242:			// read the generation again and report it as the settings change
243:			// it is (review_f_f_fix N5).
244:			var mismatch *VisionSettingsMismatch
245:			if errors.As(err, &mismatch) {
246:				if fence := checkSettingsGeneration(runCtx, attempt); errors.Is(fence, ErrSettingsChanged) {
247:					return nil, fence
248:				}
249:			}
250:			return nil, err
251:		}
252:	}
253:	held, release, shared, err := p.holdTenant(runCtx, attempt)
254:	if err != nil {
255:		return nil, fmt.Errorf("collection lock: %w", err)
256:	}
257:	defer release()
258:	// The settings fence: under the tenant lock a settings change cannot
259:	// commit, so a generation equal to the run's holds for the whole call.
260:	if err := checkSettingsGeneration(held, attempt); err != nil {

 succeeded in 0ms:
259:func (r *Runner) Run(ctx context.Context, in Input, progress Progress) (*Output, error) {
260:	if in.Task == nil || in.Task.PipelineLogID == nil || *in.Task.PipelineLogID == "" {
261:		return nil, errors.New("fork profile: task has no run identity")
262:	}
263:	doc, kb := in.Doc, in.KB
264:	if err := refuseCustomPipeline(doc); err != nil {
265:		return nil, err
266:	}
267:	profile, err := r.Store.Profile(ctx, kb.ID)
268:	if err != nil {
269:		return nil, fmt.Errorf("fork profile: %w", err)
270:	}
271:	if profile == nil || profile.Profile != entity.ForkProfileV1 {
272:		return nil, errors.New("fork profile: dataset has no fork profile")
273:	}
274:	if in.Defaults, err = r.Store.TenantDefaults(ctx, in.Tenant.ID); err != nil {
275:		return nil, fmt.Errorf("fork profile: tenant default models: %w", err)
276:	}
277:	gated, release, err := holdLargeSource(ctx, doc, r.LargeSourceLock, LargeSourceWait, r.LockTTL, r.LockRenewEvery)
278:	if err != nil {
279:		return nil, err
280:	}
281:	defer release()
282:	if doc.Size > largeSource {
283:		owner, ok := r.Sidecar.(interface{ ChildExclusion() *ChildExclusion })
284:		if !ok {
285:			return nil, errNoChildExclusion
286:		}
287:		held, releaseExclusive, err := owner.ChildExclusion().Exclusive(gated, doc.ID)
288:		if err != nil {
289:			return nil, leaseError(gated, err)
290:		}
291:		defer releaseExclusive()
292:		gated = held
293:	}
294:	// The gate's context is a child of ctx: a lost gate ends a call with a
295:	// bare context.Canceled, which must not read as a user stop.
296:	out, err := r.run(gated, in, profile, progress)
297:	return out, leaseError(gated, err)
298:}
299:
300:// run is Run after the gate: it reads the source and runs the document.
301:func (r *Runner) run(ctx context.Context, in Input, profile *entity.ForkDatasetProfile, progress Progress) (*Output, error) {
302:	doc, kb := in.Doc, in.KB
303:	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: kb.ID, DocID: doc.ID, Generation: *in.Task.PipelineLogID}
304:
305:	source, err := r.Store.SourceBytes(ctx, doc)
306:	if err != nil {
307:		return nil, fmt.Errorf("fork profile: read source: %w", err)
308:	}
309:	// The fork's task and digest carry the document row's size; it must be
310:	// the stored source's size.
311:	if doc.Size != int64(len(source)) {
312:		return nil, fmt.Errorf("fork profile: document size %d differs from the stored source (%d bytes)", doc.Size, len(source))
313:	}
314:	sum := sha256.Sum256(source)
315:	src := visioncanonical.Source{Name: docName(doc), SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(source)}
316:	docConfig, err := r.Store.DocumentConfig(ctx, doc.ID)
317:	if err != nil {
318:		return nil, fmt.Errorf("fork profile: document config: %w", err)
319:	}
320:	parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)
321:
322:	plan, err := r.Sidecar.Plan(ctx, planRequest(in, scope, src, parserConfig, kbParserConfig))
323:	if err != nil {
324:		return nil, fmt.Errorf("fork profile: plan: %w", err)
325:	}
326:	if len(plan.Refused) > 0 {
327:		return nil, fmt.Errorf("%w: %s", ErrNotAdmitted, strings.Join(plan.Refused, ", "))
328:	}
329:	// The run-only checks (this process's environment and the plan's ranges) and
330:	// the model checks the request shares (admitModels) come before anything is
331:	// purged or written. A plan with no range resolves no model, as the fork
332:	// fails such a document before any model is used.
333:	var models admittedModels
334:	if len(plan.Ranges) > 0 {
335:		if err := r.runOnlyChecks(plan, doc.Type); err != nil {
336:			return nil, err
337:		}
338:		if models, err = admitModels(ctx, r.Models, r.ChatMode, r.ChatStubURL, scope.TenantID, kb, in.Defaults.LLMID,
339:			modelNeeds{vision: plan.Vision, settings: plan.VisionSettings, toc: plan.TOC}); err != nil {
340:			return nil, err
341:		}
342:	}
343:
344:	// A prior fork run of this document (a rerun, a redelivery) leaves points,
345:	// objects, metadata and ledger rows; this run starts from nothing, as the
346:	// fork's rerun does, once its own plan admitted the document. A purge that
347:	// failed after it opened (a purge-open row) is finished here too, so the
348:	// row goes with this run's purge (VG design §8 row 4).
349:	prior, err := r.Store.Ledger(ctx, doc.ID)
350:	if err != nil {
351:		return nil, fmt.Errorf("fork profile: read ledger: %w", err)
352:	}
353:	purgeOpen := false
354:	if len(prior) == 0 {
355:		if purgeOpen, err = r.Store.PurgeOpen(ctx, doc.ID); err != nil {
356:			return nil, fmt.Errorf("fork profile: read purge-open row: %w", err)
357:		}
358:	}
359:	if len(prior) > 0 || purgeOpen {
360:		if err := r.Purger.PurgeDocument(ctx, scope.TenantID, scope.KBID, scope.DocID); err != nil {
361:			return nil, fmt.Errorf("fork profile: purge prior run: %w", err)
362:		}
363:	}
364:	if len(plan.Ranges) == 0 {
365:		// The fork's queue_tasks resets the document's counts to zero and fails the
366:		// document with this message when it queues no task (0 pages, an unreadable
367:		// PDF, an empty range, an empty table), writing no task row and seeding no
368:		// counter. Go ends the run the same way: no ledger, and the failed task
369:		// carries this text as its terminal message. The fork deletes the prior
370:		// output first, so a prior run is purged above. The document's counts are
371:		// already zero, with the knowledge base moved by the same delta: the run
372:		// start took them out (L16, resetDocumentForRun).
373:		return nil, ErrNothingToParse
374:	}
375:
376:	ledger := make([]*entity.Task, len(plan.Ranges))
377:	for i, rng := range plan.Ranges {
378:		digest := rng.Digest
379:		ledger[i] = &entity.Task{ID: ledgerID(in.Task.ID, scope.Generation, i, rng), DocID: doc.ID,
380:			FromPage: rng.FromPage, ToPage: rng.ToPage, Digest: &digest}
381:	}
382:	if err := r.Store.CreateLedger(ctx, ledger); err != nil {
383:		return nil, fmt.Errorf("fork profile: write ledger: %w", err)
384:	}
385:	vision, chat, modelConfig := models.vision, models.chat, models.embedding
386:	if progress != nil {
387:		progress.Total(ctx, 2*len(plan.Ranges))
388:	}
389:
390:	out := &Output{Enrichment: plan.Enrichment, SettingsGeneration: profile.SettingsGeneration}
391:	canonical := func(ctx context.Context, i int) (*visioncanonical.Result, map[string]any, error) {
392:		task := forkTask(in, scope, src, ledger[i].ID, plan.Ranges[i], parserConfig, kbParserConfig, len(source))
393:		return r.canonicalRange(ctx, scope, src, task, ledger[i].ID)
394:	}
395:	// Canonical calls may run ahead (lookahead.go); the index stays in range
396:	// order under ctx, and so do the Steps, the ledger, the counts and the fold.
397:	// The run counts in the child budget until every look-ahead child is
398:	// reaped: its leave is deferred before ahead.stop, so it runs after it.
399:	leave := r.Children.enter()
400:	defer leave()
401:	ahead := r.lookahead(ctx, doc, plan.Ranges, canonical)
402:	defer ahead.stop()
403:	fail := func(err error) error {
404:		if ahead == nil {
405:			return err
406:		}
407:		return ahead.fail(err)
408:	}
409:	for i, rng := range plan.Ranges {
410:		task := forkTask(in, scope, src, ledger[i].ID, rng, parserConfig, kbParserConfig, len(source))
411:		var chunks *visioncanonical.Result
412:		var metadata map[string]any
413:		if ahead == nil {
414:			if chunks, metadata, err = canonical(ctx, i); err != nil {
415:				return nil, rangeError(rng, err)
416:			}
417:		} else if chunks, metadata, err = ahead.take(i); err != nil {
418:			return nil, err
419:		}
420:		if progress != nil {
421:			progress.Step(ctx, fmt.Sprintf("canonical %d-%d", rng.FromPage, rng.ToPage), fmt.Sprintf("Page(%d~%d): %d chunks", rng.FromPage+1, rng.ToPage, len(chunks.Chunks)))
422:		}
423:		if ahead != nil {
424:			// An origin recorded since take admits no further index.
425:			if err := ahead.admit(); err != nil {
426:				return nil, err
427:			}
428:		}
429:		indexed, err := r.indexRange(ctx, in, scope, src, task, ledger[i].ID, rng, chunks, modelConfig, vision, chat, profile.SettingsGeneration)
430:		if err != nil {
431:			return nil, fail(rangeError(rng, err))
432:		}
433:		if err := r.Store.CompleteRange(ctx, ledger[i].ID); err != nil {
434:			return nil, fail(fmt.Errorf("fork profile: complete range: %w", err))
435:		}
436:		// Logged whether or not progress is reported.
437:		skips := regionSkipReport(in, ledger[i].ID, indexed)
438:		if progress != nil {
439:			progress.Step(ctx, fmt.Sprintf("index %d-%d", rng.FromPage, rng.ToPage),
440:				fmt.Sprintf("Page(%d~%d): indexed %d chunks%s%s%s", rng.FromPage+1, rng.ToPage, indexed.ChunkCount, tocReport(indexed),

exec
/bin/bash -lc "rtk proxy rg -n 'Exclusion|Sidecar\\.(Plan|Canonical|Index)|Enricher.Enrich|builder.VisualGraph|runner.Run|\\.Runner.Run' internal/ingestion internal/service/dataset/fork_vision_settings.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
internal/ingestion/service/fork_visual_graph.go:347:	run, runErr := s.builder.VisualGraph(held, in)
internal/ingestion/forkrun/index_slots_test.go:274:				Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/runner.go:283:		owner, ok := r.Sidecar.(interface{ ChildExclusion() *ChildExclusion })
internal/ingestion/forkrun/runner.go:285:			return nil, errNoChildExclusion
internal/ingestion/forkrun/runner.go:287:		held, releaseExclusive, err := owner.ChildExclusion().Exclusive(gated, doc.ID)
internal/ingestion/forkrun/runner.go:322:	plan, err := r.Sidecar.Plan(ctx, planRequest(in, scope, src, parserConfig, kbParserConfig))
internal/ingestion/forkrun/runner.go:470:	result, err := r.Sidecar.Canonical(ctx, request, visioncanonical.Expected{RequestID: requestID, Scope: scope,
internal/ingestion/forkrun/runner.go:744:	result, err := r.Sidecar.Index(ctx, request, attempt)
internal/ingestion/forkrun/exclusion.go:15:// ChildExclusion is the ingestor's process-local exclusion over its sidecar
internal/ingestion/forkrun/exclusion.go:29:type ChildExclusion struct {
internal/ingestion/forkrun/exclusion.go:48:// errNoChildExclusion is a spawn entry, or a large document's run, on a
internal/ingestion/forkrun/exclusion.go:50:var errNoChildExclusion = errors.New("fork profile: no child exclusion is configured")
internal/ingestion/forkrun/exclusion.go:52:func NewChildExclusion() *ChildExclusion {
internal/ingestion/forkrun/exclusion.go:53:	return &ChildExclusion{changed: make(chan struct{})}
internal/ingestion/forkrun/exclusion.go:59:func (e *ChildExclusion) Shared(ctx context.Context, kind, docID string) (func(), error) {
internal/ingestion/forkrun/exclusion.go:61:		return nil, errNoChildExclusion
internal/ingestion/forkrun/exclusion.go:101:func (e *ChildExclusion) Exclusive(ctx context.Context, docID string) (context.Context, func(), error) {
internal/ingestion/forkrun/exclusion.go:103:		return nil, nil, errNoChildExclusion
internal/ingestion/forkrun/exclusion.go:138:func (e *ChildExclusion) wait(ctx context.Context) error {
internal/ingestion/forkrun/exclusion.go:158:func (e *ChildExclusion) broadcast() {
internal/ingestion/forkrun/exclusion.go:163:func (e *ChildExclusion) dropPending(docID string) {
internal/ingestion/forkrun/exclusion.go:174:func (e *ChildExclusion) largeDocID() string {
internal/ingestion/service/fork_document.go:95:		Exclusion:  forkrun.NewChildExclusion(),
internal/ingestion/service/fork_document.go:249:	out, err := runner.Run(ctx, forkrun.Input{Task: ingestionTask, Doc: &docTaskCtx.Doc, KB: &docTaskCtx.KB, Tenant: &docTaskCtx.Tenant},
internal/ingestion/forkrun/exclusion_test.go:28:func (e *ChildExclusion) state() (shared int, exclusive bool, pending int) {
internal/ingestion/forkrun/exclusion_test.go:41:func takeShared(e *ChildExclusion, ctx context.Context, kind, docID string) *sharedTake {
internal/ingestion/forkrun/exclusion_test.go:57:func takeExclusive(e *ChildExclusion, ctx context.Context, docID string) *exclusiveTake {
internal/ingestion/forkrun/exclusion_test.go:91:func TestChildExclusionSharedHoldersOverlap(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:92:	e := NewChildExclusion()
internal/ingestion/forkrun/exclusion_test.go:111:func TestChildExclusionExclusiveWaitsForEveryHolder(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:113:	e := NewChildExclusion()
internal/ingestion/forkrun/exclusion_test.go:150:func TestChildExclusionPendingExclusiveBlocksNewSharedTakes(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:151:	e := NewChildExclusion()
internal/ingestion/forkrun/exclusion_test.go:180:func TestChildExclusionCancelledPendingExclusiveClearsThePreference(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:181:	e := NewChildExclusion()
internal/ingestion/forkrun/exclusion_test.go:206:func TestChildExclusionOwnerTokenPasses(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:207:	e := NewChildExclusion()
internal/ingestion/forkrun/exclusion_test.go:236:func TestChildExclusionWaitReturnsTheContextError(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:239:			e := NewChildExclusion()
internal/ingestion/forkrun/exclusion_test.go:267:func TestChildExclusionWaitReturnsALostLease(t *testing.T) {
internal/ingestion/forkrun/exclusion_test.go:269:		e := NewChildExclusion()
internal/ingestion/forkrun/exclusion_test.go:286:		e := NewChildExclusion()
internal/ingestion/forkrun/visualgraph_test.go:447:		Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/vision_test.go:57:	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/vision_test.go:113:	if _, err := runner.Run(context.Background(), epubInput(), nil); err != nil {
internal/ingestion/forkrun/vision_test.go:126:	if _, err := runner.Run(context.Background(), testInput(), nil); err == nil || !strings.Contains(err.Error(), "exceeds the vision gateway") ||
internal/ingestion/forkrun/vision_test.go:155:	if _, err := runner.Run(context.Background(), in, nil); err != nil {
internal/ingestion/forkrun/vision_test.go:159:	// ProcessSidecar.Index sets the attempt's gateway URL; any http URL.
internal/ingestion/forkrun/vision_test.go:186:	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/vision_test.go:223:		if _, err := runner.Run(context.Background(), testInput(), nil); err == nil || len(store.ledger) != 0 || len(sidecar.canonCall) != 0 {
internal/ingestion/forkrun/vision_test.go:230:	if _, err := runner.Run(context.Background(), testInput(), nil); !errors.Is(err, ErrVisionKeyPayload) {
internal/ingestion/forkrun/vision_test.go:613:		Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/vision_test.go:651:	if _, err := textSidecar.Index(context.Background(), textRequest, textAttempt); err == nil {
internal/ingestion/forkrun/budget_test.go:458:	out, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/budget_test.go:508:	out, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/budget_test.go:549:	out, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/budget_test.go:693:	_, err := runner.Run(context.Background(), testInput(), progress)
internal/ingestion/forkrun/budget_test.go:719:	_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/budget_test.go:751:		_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/budget_test.go:797:			if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/budget_test.go:832:	_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/failure_message_test.go:169:				Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/toc_test.go:107:	if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
internal/ingestion/forkrun/toc_test.go:151:		if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
internal/ingestion/forkrun/toc_test.go:182:	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/toc_test.go:293:		_, err := runner.Run(context.Background(), tocInput(), nil)
internal/ingestion/forkrun/toc_test.go:315:		_, err := runner.Run(context.Background(), tocInput(), nil)
internal/ingestion/forkrun/toc_test.go:326:		return runner.Run(context.Background(), tocInput(), nil)
internal/ingestion/forkrun/toc_test.go:334:	if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
internal/ingestion/forkrun/toc_test.go:341:	if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
internal/ingestion/forkrun/admit_test.go:149:			_, runErr := runner.Run(context.Background(), in, nil)
internal/ingestion/forkrun/admit_test.go:171:		if _, err := runner.Run(context.Background(), in, nil); !errors.Is(err, ErrNothingToParse) || fmt.Sprint(store.order) != "[purge]" || models.embedAsked != 0 {
internal/ingestion/forkrun/visualgraph.go:172:	releaseShared, err := p.Exclusion.Shared(ctx, "visual_graph", in.KBID)
internal/ingestion/forkrun/visualgraph.go:174:	case errors.Is(err, errNoChildExclusion):
internal/ingestion/forkrun/enrich.go:196:	call, err := r.Enricher.Enrich(ctx, request, attempt)
internal/ingestion/forkrun/enrich.go:241:	releaseShared, err := p.Exclusion.Shared(ctx, "enrich", attempt.DocID)
internal/ingestion/forkrun/sidecar_test.go:123:		Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/sidecar_test.go:223:		Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/sidecar_test.go:256:	return &ProcessSidecar{Exclusion: NewChildExclusion(), QdrantURL: qdrantURL, HTTPClient: http.DefaultClient, Command: visioncanonical.Command{Executable: "/nonexistent/sidecar"},
internal/ingestion/forkrun/sidecar_test.go:552:		Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/sidecar_test.go:672:				Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/vision_replay_manual_test.go:387:		Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/vision_replay_manual_test.go:426:	out, err := runner.Run(runCtx, forkrun.Input{Task: task, Doc: &doc, KB: &kb, Tenant: &tenant}, nil)
internal/ingestion/forkrun/record_manual_test.go:209:		sidecar := &recordingSidecar{inner: &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: python,
internal/ingestion/forkrun/record_manual_test.go:220:		_, err := runner.Run(context.Background(), Input{
internal/ingestion/forkrun/enrich_test.go:413:	return &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkEnrichHelperProcess$"},
internal/ingestion/forkrun/plan_manual_test.go:39:	sidecar := &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: python, Args: []string{"-B", dir + "/canonical.py"}, Dir: dir},
internal/ingestion/forkrun/large_source_test.go:50:	return s.fakeSidecar.Plan(ctx, request)
internal/ingestion/forkrun/large_source_test.go:63:	return s.fakeSidecar.Canonical(ctx, request, expected, workdir)
internal/ingestion/forkrun/large_source_test.go:68:	return s.fakeSidecar.Index(ctx, request, attempt)
internal/ingestion/forkrun/large_source_test.go:115:	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/large_source_test.go:133:			_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/large_source_test.go:158:	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/large_source_test.go:180:	_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/large_source_test.go:201:			_, err := runner.Run(ctx, testInput(), nil)
internal/ingestion/forkrun/large_source_test.go:235:		_, err := runner.Run(parent, testInput(), nil)
internal/ingestion/forkrun/large_source_test.go:259:	_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/runner_test.go:72:	exclusion *ChildExclusion
internal/ingestion/forkrun/runner_test.go:75:func (f *fakeSidecar) ChildExclusion() *ChildExclusion { return f.exclusion }
internal/ingestion/forkrun/runner_test.go:371:		sidecar.exclusion = NewChildExclusion()
internal/ingestion/forkrun/runner_test.go:562:			_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/runner_test.go:574:	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/runner_test.go:599:			if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/runner_test.go:621:	_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/runner_test.go:641:	_, err := runner.Run(context.Background(), in, nil)
internal/ingestion/forkrun/runner_test.go:650:	if _, err := runner.Run(context.Background(), in, nil); err != nil {
internal/ingestion/forkrun/runner_test.go:792:	if _, err := runner.Run(context.Background(), testInput(), progress); err != nil {
internal/ingestion/forkrun/sidecar.go:134:// holds Exclusion shared around its child, before any Kvrocks lease
internal/ingestion/forkrun/sidecar.go:139:	// Exclusion is the process's child exclusion, required: without it every
internal/ingestion/forkrun/sidecar.go:141:	Exclusion *ChildExclusion
internal/ingestion/forkrun/sidecar.go:166:// ChildExclusion is the process's child exclusion, which Runner.Run holds
internal/ingestion/forkrun/sidecar.go:168:func (p *ProcessSidecar) ChildExclusion() *ChildExclusion { return p.Exclusion }
internal/ingestion/forkrun/sidecar.go:171:	release, err := p.Exclusion.Shared(ctx, "plan", request.Scope.DocID)
internal/ingestion/forkrun/sidecar.go:187:	release, err := p.Exclusion.Shared(ctx, "canonical", expected.Scope.DocID)
internal/ingestion/forkrun/sidecar.go:212:	releaseShared, err := p.Exclusion.Shared(ctx, "index", attempt.DocID)
internal/ingestion/forkrun/lookahead_test.go:158:	return s.fakeSidecar.Canonical(ctx, request, expected, workdir)
internal/ingestion/forkrun/lookahead_test.go:170:	return s.fakeSidecar.Index(ctx, request, attempt)
internal/ingestion/forkrun/lookahead_test.go:351:			if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/lookahead_test.go:398:	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/lookahead_test.go:570:	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
internal/ingestion/forkrun/lookahead_test.go:651:				Exclusion: NewChildExclusion(),
internal/ingestion/forkrun/lookahead_test.go:667:			_, err := runner.Run(ctx, testInput(), nil)
internal/ingestion/forkrun/lookahead_test.go:690:	p := &ProcessSidecar{Exclusion: NewChildExclusion(), Command: visioncanonical.Command{Executable: "/nonexistent", Env: env}, Limits: Limits{Canonical: testLimits()}}
internal/ingestion/forkrun/exclusion_entries_test.go:33:// TestForkExclusionHelperProcess is a fake sidecar of any mode: it reads its
internal/ingestion/forkrun/exclusion_entries_test.go:36:func TestForkExclusionHelperProcess(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:59:	return visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkExclusionHelperProcess$"},
internal/ingestion/forkrun/exclusion_entries_test.go:75:func entrySidecar(lock *ChildExclusion, reg *memLocks, command visioncanonical.Command, qdrantURL string) *ProcessSidecar {
internal/ingestion/forkrun/exclusion_entries_test.go:76:	return &ProcessSidecar{Exclusion: lock, Command: command,
internal/ingestion/forkrun/exclusion_entries_test.go:118:	lock *ChildExclusion
internal/ingestion/forkrun/exclusion_entries_test.go:130:func (s *exclusionSidecar) ChildExclusion() *ChildExclusion { return s.lock }
internal/ingestion/forkrun/exclusion_entries_test.go:150:	return s.fakeSidecar.Plan(ctx, request)
internal/ingestion/forkrun/exclusion_entries_test.go:158:	return s.fakeSidecar.Canonical(ctx, request, expected, workdir)
internal/ingestion/forkrun/exclusion_entries_test.go:166:	return s.fakeSidecar.Index(ctx, request, attempt)
internal/ingestion/forkrun/exclusion_entries_test.go:172:	lock *ChildExclusion
internal/ingestion/forkrun/exclusion_entries_test.go:186:	lock *ChildExclusion
internal/ingestion/forkrun/exclusion_entries_test.go:207:func exclusionRunner(t *testing.T, lock *ChildExclusion, reg *memLocks, fake *fakeSidecar) (*Runner, *exclusionSidecar) {
internal/ingestion/forkrun/exclusion_entries_test.go:225:		_, err := runner.Run(ctx, testInput(), nil)
internal/ingestion/forkrun/exclusion_entries_test.go:260:// noExclusionSidecar is a Sidecar without ChildExclusion().
internal/ingestion/forkrun/exclusion_entries_test.go:261:type noExclusionSidecar struct{ Sidecar }
internal/ingestion/forkrun/exclusion_entries_test.go:266:func TestEntriesRefuseWithoutTheChildExclusion(t *testing.T) {
internal/ingestion/forkrun/exclusion_entries_test.go:271:	if _, err := sidecar.Plan(ctx, planInputs()); !errors.Is(err, errNoChildExclusion) {
internal/ingestion/forkrun/exclusion_entries_test.go:274:	if _, err := sidecar.Canonical(ctx, []byte("{}"), visioncanonical.Expected{}, ""); !errors.Is(err, errNoChildExclusion) {
internal/ingestion/forkrun/exclusion_entries_test.go:278:	if _, err := sidecar.Index(ctx, request, attempt); !errors.Is(err, errNoChildExclusion) {
internal/ingestion/forkrun/exclusion_entries_test.go:283:	if _, err := sidecar.Enrich(ctx, enrichRequest, enrichAttempt); !errors.Is(err, errNoChildExclusion) {
internal/ingestion/forkrun/exclusion_entries_test.go:287:	e.sidecar.Exclusion = nil
internal/ingestion/forkrun/exclusion_entries_test.go:289:	if !errors.Is(err, errNoChildExclusion) || run.Outcome != VisualGraphFailed || run.Mutated {
internal/ingestion/forkrun/exclusion_entries_test.go:298:		"no method": noExclusionSidecar{&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}},
internal/ingestion/forkrun/exclusion_entries_test.go:304:			runner, _ := exclusionRunner(t, NewChildExclusion(), reg, fake)
internal/ingestion/forkrun/exclusion_entries_test.go:306:			_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/exclusion_entries_test.go:307:			if !errors.Is(err, errNoChildExclusion) || fake.planned != 0 {
internal/ingestion/forkrun/exclusion_entries_test.go:342:			lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:374:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:400:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:401:	e.sidecar.Exclusion = lock
internal/ingestion/forkrun/exclusion_entries_test.go:448:			lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:498:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:502:	index.Exclusion = lock
internal/ingestion/forkrun/exclusion_entries_test.go:541:			lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:544:			_, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/exclusion_entries_test.go:568:			lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:595:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:652:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:698:			lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:735:			lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:787:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:821:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:865:			lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:866:			e.sidecar.Exclusion = lock
internal/ingestion/forkrun/exclusion_entries_test.go:915:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:933:	out, err := runner.Run(context.Background(), testInput(), nil)
internal/ingestion/forkrun/exclusion_entries_test.go:962:	lock := NewChildExclusion()
internal/ingestion/forkrun/exclusion_entries_test.go:1007:	lock := NewChildExclusion()
internal/ingestion/component/knowledge_compiler/tree/graph.go:339:			// Exclusion is the default in payloadDescription, so evidence never
internal/ingestion/component/knowledge_compiler/common/indextext_test.go:25:func TestPayloadDescriptionHonoursCustomExclusion(t *testing.T) {

mcp: codegraph/codegraph_explore started
mcp: codegraph/codegraph_explore (completed)
exec
/bin/bash -lc "rtk proxy rg -n 'func LeaseLost|func leaseError|func .*run|hold\\(|VisualGraph\\(|\\.Plan\\(|\\.Enrich\\(' internal/ingestion/forkrun/lease.go internal/ingestion/service/fork_visual_graph.go internal/ingestion/forkrun/enrichment.go internal/ingestion/forkrun/enrich.go internal/ingestion/service/fork_document.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
internal/ingestion/service/fork_document.go:44:func (e *Ingestor) forkRunner() (*forkrun.Runner, error) {
internal/ingestion/service/fork_document.go:54:func newForkRunner() (*forkrun.Runner, error) {
internal/ingestion/service/fork_document.go:148:func NewForkModels(catalog *forkrun.FactoryCatalog) forkrun.Models {
internal/ingestion/service/fork_document.go:236:func (e *Ingestor) runForkDocument(ctx context.Context, ingestionTask *entity.IngestionTask, docTaskCtx *taskpkg.TaskContext) error {
internal/ingestion/service/fork_document.go:265:func forkPipelineResult(docTaskCtx *taskpkg.TaskContext, out *forkrun.Output, start time.Time) *taskpkg.PipelineResult {
internal/ingestion/service/fork_document.go:389:func (e *Ingestor) purgeForkDocument(db *gorm.DB, runner *forkrun.Runner, c forkPurgeCandidate) error {
internal/ingestion/forkrun/enrich.go:196:	call, err := r.Enricher.Enrich(ctx, request, attempt)
internal/ingestion/service/fork_visual_graph.go:30:	VisualGraph(ctx context.Context, in forkrun.VisualGraphInput) (forkrun.VisualGraphRun, error)
internal/ingestion/service/fork_visual_graph.go:36:	WipeVisualGraph(ctx context.Context, index, kbID string) error
internal/ingestion/service/fork_visual_graph.go:347:	run, runErr := s.builder.VisualGraph(held, in)
internal/ingestion/service/fork_visual_graph.go:362:func (s *visualGraphSweep) snapshot(ctx context.Context, kbID, owner string, in *forkrun.VisualGraphInput) (string, error) {
internal/ingestion/service/fork_visual_graph.go:419:func (s *visualGraphSweep) end(held context.Context, kb *entity.Knowledgebase, owner string, run forkrun.VisualGraphRun) string {
internal/ingestion/service/fork_visual_graph.go:512:	if err := wiper.WipeVisualGraph(ctx, forkrun.TenantCollection(kb.TenantID), kb.ID); err != nil {
internal/ingestion/forkrun/lease.go:48:	return hold(ctx, lock, RunLeaseTTL, RunLeaseRenew)
internal/ingestion/forkrun/lease.go:54:	return hold(ctx, lock, ttl, renewEvery)
internal/ingestion/forkrun/lease.go:60:func LeaseLost(ctx context.Context, err error) bool {
internal/ingestion/forkrun/lease.go:67:func hold(ctx context.Context, lock Lock, ttl, renewEvery time.Duration) (context.Context, func(), error) {
internal/ingestion/forkrun/enrichment.go:818:	plan, err := b.Planner.Plan(held, planRequest(in, scope, src, parserConfig, kbParserConfig))

mcp: codegraph/codegraph_explore started
mcp: codegraph/codegraph_explore (completed)
exec
/bin/bash -lc "rtk proxy awk 'NR>=290 && NR<=350 {print NR \":\" "'$0}'"' internal/ingestion/service/fork_visual_graph.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
290:
291:// deleteOffMarker deletes the marker of a dataset whose visual graph is off,
292:// under its lease: a build that is still running (the flag is read at the
293:// gate only) keeps the marker.
294:func (s *visualGraphSweep) deleteOffMarker(ctx context.Context, kbID string) (string, string, error) {
295:	_, release, err := s.holdLease(ctx, kbID, fmt.Sprintf("%s:vg-off:%d", s.owner, time.Now().UnixNano()))
296:	if errors.Is(err, forkrun.ErrLeaseUnavailable) {
297:		return vgStepMarkerKept, "", nil
298:	}
299:	if err != nil {
300:		return vgStepError, "", err
301:	}
302:	defer release()
303:	if err := s.deleteMarker(ctx, kbID); err != nil {
304:		return vgStepError, "", err
305:	}
306:	return vgStepMarkerDeleted, "", nil
307:}
308:
309:// build runs under the dataset's lease. The gate is read again under it (a
310:// build on another ingestor may have just published, or a parse started);
311:// the inputs are resolved; the snapshot arms the build row; the build runs
312:// and its outcome is written (end).
313:func (s *visualGraphSweep) build(held context.Context, kbID, owner string) (string, string, error) {
314:	rows, err := visualGraphGateRows(held, s.db, "", kbID)
315:	if err != nil {
316:		return vgStepError, "", err
317:	}
318:	if len(rows) == 0 || rows[0].KbRow == nil {
319:		return vgStepGone, "", nil
320:	}
321:	if !visualGraphOn(rows[0].ParserConfig) {
322:		return vgStepOff, "", nil
323:	}
324:	if due, err := dao.Due(held, s.db, kbID); err != nil || !due {
325:		return vgStepNotDue, "", err
326:	}
327:	if step := rows[0].blocked(); step != "" {
328:		return step, "", nil
329:	}
330:	var kbs []entity.Knowledgebase
331:	if err := s.db.WithContext(held).Where("id = ?", kbID).Limit(1).Find(&kbs).Error; err != nil {
332:		return vgStepError, "", err
333:	}
334:	if len(kbs) == 0 {
335:		return vgStepGone, "", nil
336:	}
337:	kb := &kbs[0]
338:	in, err := s.prepare(held, kb)
339:	if err != nil {
340:		return vgStepError, "", fmt.Errorf("visual graph inputs: %w", err)
341:	}
342:	step, err := s.snapshot(held, kbID, owner, &in)
343:	if step != "" || err != nil {
344:		return step, "", err
345:	}
346:	in.BuildID, in.DB, in.Engine = dao.VisualGraphBuildID(kbID), s.db, s.engine
347:	run, runErr := s.builder.VisualGraph(held, in)
348:	if runErr != nil {
349:		common.Info("fork visual-graph build did not succeed", zap.String("kb_id", kbID), zap.String("outcome", string(run.Outcome)),
350:			zap.Error(runErr))

codex
I found a concrete leak in `VisualGraph`: if Shared succeeds and the build lease is then reported lost, the function returns before registering `releaseShared`. That leaves a permanent shared holder; a later large run waits forever on it, and its pending writer entry blocks new shared calls. The same path is reachable when a release broadcast wins the race with lease-loss cancellation.

exec
/bin/bash -lc "rtk proxy awk 'NR>=760 && NR<=825 {print NR \":\" "'$0}'"' internal/ingestion/forkrun/enrichment.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
760:		return BackfillNothingParsed, "", nil
761:	}
762:	parse, err := ingestionTaskOf(held, b.Rows.DB, docID)
763:	switch {
764:	case err != nil:
765:		return "", "", err
766:	case parse == nil:
767:		return BackfillNothingParsed, "", nil
768:	case common.IsActiveTaskStatus(parse.Status):
769:		return BackfillWaiting, "", nil
770:	case parse.Status != common.COMPLETED || parseGeneration(parse) == "":
771:		return BackfillNothingParsed, "", nil
772:	}
773:	in, err := b.input(held, parse)
774:	if err != nil {
775:		return "", "", err
776:	}
777:	profile, err := b.Store.Profile(held, in.KB.ID)
778:	if err != nil {
779:		return "", "", fmt.Errorf("fork profile: %w", err)
780:	}
781:	if profile == nil || profile.Profile != entity.ForkProfileV1 {
782:		return "", "", errors.New("fork profile: dataset has no fork profile")
783:	}
784:	// The gate is tried once: a marker waits for the next pass instead of
785:	// holding the pass, and is never counted for it (ResolveMarker).
786:	gated, release, err := holdLargeSource(held, in.Doc, b.LargeSourceLock, 0, b.LockTTL, b.LockRenewEvery)
787:	if errors.Is(err, errNoLargeSourceGate) {
788:		common.Warn("fork enrichment backfill: no large-source gate is configured; the marker waits", zap.String("doc_id", docID))
789:		return "", "", fmt.Errorf("%w (%v)", ErrLargeSourceBusy, err)
790:	}
791:	if err != nil {
792:		return "", "", err
793:	}
794:	defer release()
795:	// A lost gate ends a call with a bare context.Canceled: report it as lost.
796:	outcome, id, err := b.queueSource(gated, docID, in, parse, profile)
797:	return outcome, id, leaseError(gated, err)
798:}
799:
800:// queueSource is Queue after the gate: it reads the source, plans and queues.
801:func (b *EnrichmentBackfill) queueSource(held context.Context, docID string, in Input, parse *entity.IngestionTask,
802:	profile *entity.ForkDatasetProfile) (BackfillOutcome, string, error) {
803:	source, err := b.Store.SourceBytes(held, in.Doc)
804:	if err != nil {
805:		return "", "", fmt.Errorf("fork profile: read source: %w", err)
806:	}
807:	if in.Doc.Size != int64(len(source)) {
808:		return "", "", fmt.Errorf("fork profile: document size %d differs from the stored source (%d bytes)", in.Doc.Size, len(source))
809:	}
810:	sum := sha256.Sum256(source)
811:	src := visioncanonical.Source{Name: docName(in.Doc), SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(source)}
812:	docConfig, err := b.Store.DocumentConfig(held, docID)
813:	if err != nil {
814:		return "", "", fmt.Errorf("fork profile: document config: %w", err)
815:	}
816:	parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)
817:	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: docID, Generation: parseGeneration(parse)}
818:	plan, err := b.Planner.Plan(held, planRequest(in, scope, src, parserConfig, kbParserConfig))
819:	if err != nil {
820:		return "", "", fmt.Errorf("fork profile: plan: %w", err)
821:	}
822:	if len(plan.Refused) > 0 {
823:		return "", "", fmt.Errorf("%w: %s", ErrNotAdmitted, strings.Join(plan.Refused, ", "))
824:	}
825:	if !plan.Enrichment.Enabled {

exec
/bin/bash -lc 'rtk proxy git branch --show-current' in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk proxy awk 'NR>=450 && NR<=500 {print NR \":\" "'$0}'"' internal/ingestion/forkrun/runner.go" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
lab/u2-exclusive

 succeeded in 0ms:
450:		}
451:		if metadata != nil {
452:			out.Metadata = foldMetadata(out.Metadata, metadata)
453:		}
454:	}
455:	return out, nil
456:}
457:
458:func (r *Runner) canonicalRange(ctx context.Context, scope visioncanonical.Scope, src visioncanonical.Source, task map[string]any, taskID string) (*visioncanonical.Result, map[string]any, error) {
459:	taskJSON, err := json.Marshal(task)
460:	if err != nil {
461:		return nil, nil, err
462:	}
463:	requestID := "canonical-" + taskID
464:	request, err := json.Marshal(visioncanonical.Request{Schema: visioncanonical.Schema, RequestID: requestID, Scope: scope,
465:		Profile: visioncanonical.Profile, Source: src, Task: taskJSON})
466:	if err != nil {
467:		return nil, nil, err
468:	}
469:	workdir := canonicalWorkdir(taskID)
470:	result, err := r.Sidecar.Canonical(ctx, request, visioncanonical.Expected{RequestID: requestID, Scope: scope,
471:		SourceSHA256: src.SHA256, Provenance: r.Provenance, FreshDocument: true}, workdir)
472:	// The child is reaped and its process group killed (visioncanonical.Call)
473:	// on every outcome, so nothing writes the directory any more; a killed
474:	// child never cleans up after itself.
475:	if removeErr := os.RemoveAll(workdir); removeErr != nil {
476:		common.Warn("fork canonical working directory not removed", zap.String("task_id", taskID), zap.Error(removeErr))
477:	}
478:	if err != nil {
479:		return nil, nil, fmt.Errorf("canonical: %w", err)
480:	}
481:	// Objects are inventoried before they are stored, so a purge after any
482:	// failure finds every object this run may have written.
483:	for _, object := range result.Objects {
484:		data, err := base64.StdEncoding.DecodeString(object.BytesB64)
485:		if err != nil {
486:			return nil, nil, fmt.Errorf("object %s/%s: %w", object.Bucket, object.Key, err)
487:		}
488:		if err := ctx.Err(); err != nil {
489:			return nil, nil, err
490:		}
491:		if err := r.Store.RecordObject(ctx, scope.DocID, scope.KBID, taskID, object.Bucket, object.Key); err != nil {
492:			return nil, nil, fmt.Errorf("inventory object %s/%s: %w", object.Bucket, object.Key, err)
493:		}
494:		if err := r.Store.PutObject(ctx, object.Bucket, object.Key, data); err != nil {
495:			return nil, nil, fmt.Errorf("store object %s/%s: %w", object.Bucket, object.Key, err)
496:		}
497:	}
498:	var metadata map[string]any
499:	if result.DocumentMetadata != nil {
500:		if metadata, err = decodeNumberPreserving(result.DocumentMetadata); err != nil {

exec
/bin/bash -lc 'rtk proxy git diff --unified=3 ef377c8cc..HEAD -- internal/ingestion/forkrun/visualgraph.go' in /home/jo/rf/ragflow_go-excl
exec
/bin/bash -lc "rtk proxy git log -1 --format='%h %s'" in /home/jo/rf/ragflow_go-excl
 succeeded in 0ms:
57a32a8a0 docs(P5 U2 E3): L26 gains the child exclusion step and its pins

 succeeded in 0ms:
diff --git a/internal/ingestion/forkrun/visualgraph.go b/internal/ingestion/forkrun/visualgraph.go
index 68bb9f105..1792eedf3 100644
--- a/internal/ingestion/forkrun/visualgraph.go
+++ b/internal/ingestion/forkrun/visualgraph.go
@@ -157,7 +157,9 @@ type visualGraphWiper interface {
 // (V10). After a mutation, a superseded, contended or failed build wipes the
 // dataset's vg1 rows and verifies none is left; a lost lease or a shutdown
 // wipes nothing. The error is nil exactly for success; the outcome is always
-// set.
+// set. The child exclusion is held shared from before the build lease until
+// the call returned; a wait ended by the build lease is lease_lost, by a stop
+// shutdown, as after the call.
 func (p *ProcessSidecar) VisualGraph(ctx context.Context, in VisualGraphInput) (VisualGraphRun, error) {
 	run := VisualGraphRun{Outcome: VisualGraphFailed}
 	wiper, ok := in.Engine.(visualGraphWiper)
@@ -167,6 +169,18 @@ func (p *ProcessSidecar) VisualGraph(ctx context.Context, in VisualGraphInput) (
 	if in.DB == nil || in.CurrentGeneration == nil || p.CollectionLock == nil {
 		return run, errors.New("visual graph: no database, settings fence or collection lock is configured")
 	}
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

codex
## Impact checked

Reviewed `ef377c8cc..57a32a8a0` on `lab/u2-exclusive`. CodeGraph caller results were checked against source; its unrelated `SlotLock.Exclusive` matches were excluded.

Production callers, with paths relative to `internal/ingestion/`:

| Changed symbol | Callers |
|---|---|
| `NewChildExclusion` | `service/fork_document.go:95` |
| `ChildExclusion.Shared` | `forkrun/sidecar.go:171,187,212`; `forkrun/enrich.go:241`; `forkrun/visualgraph.go:172` |
| `ChildExclusion.Exclusive`, `ProcessSidecar.ChildExclusion` | `forkrun/runner.go:287` |
| `wait`, `broadcast`, `dropPending`, `largeDocID` | Internal acquisition/release paths in `forkrun/exclusion.go` |
| `ProcessSidecar.Plan` | `forkrun/runner.go:322`; `forkrun/enrichment.go:818` |
| `ProcessSidecar.Canonical` | `forkrun/runner.go:470`, including the look-ahead callback |
| `ProcessSidecar.Index` | `forkrun/runner.go:744` |
| `ProcessSidecar.Enrich` | `forkrun/enrich.go:196` |
| `ProcessSidecar.VisualGraph` | `service/fork_visual_graph.go:347` |
| `Runner.Run` | `service/fork_document.go:249` |

**P1 — VERIFIED by source interleaving — [visualgraph.go:176](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/visualgraph.go:176): lease loss after successful Shared acquisition leaks the holder permanently.**

Concrete interleaving:

1. `Shared` appends the VisualGraph holder and returns its release function with `err == nil` ([exclusion.go:83](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/exclusion.go:83)).
2. Before VisualGraph evaluates its switch, the build lease cancels `ctx` with `errLeaseLost`.
3. `LeaseLost(ctx, nil)` returns true because it checks `context.Cause(ctx)` independently of `err` ([lease.go:60](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/lease.go:60)).
4. VisualGraph returns at line 178, bypassing `defer releaseShared()` at line 183.
5. A subsequent large Run adds a pending exclusive and waits forever on the leaked holder. Its pending entry also blocks new shared calls until that Run is cancelled. Cancelling it cannot remove the leaked holder.

The broadcast/cancellation select race provides another route: both channels become ready, `wait` selects the broadcast, Shared installs a holder, and the same lease-loss branch leaks it.

**Fix:** register the release immediately whenever Shared succeeds, before any subsequent lease-loss check. Merely checking cancellation inside Shared cannot eliminate cancellation between its return and the switch.

**1. Lock order/deadlock:** No additional lock-order cycle found. Index takes child Shared before vision and tenant leases (`sidecar.go:212,223,253`); Enrich before tenant (`enrich.go:241,286`); VisualGraph before `vgLease.acquire` takes tenant (`visualgraph.go:172,369`). None takes child Shared beneath either lease.

Concrete look-ahead interleaving: an ahead call holds its budget grant and slot, then waits behind a pending exclusive. Existing shared children finish and release; the large Run acquires exclusive. It needs no ahead slot because large documents disable look-ahead (`lookahead.go:83`), and budget entry never waits for grants (`budget.go:44`). Cancellation invokes `stop` → cancel → wait (`lookahead.go:307`); the blocked call returns and releases its slot/grant (`lookahead.go:263,280,283`). No circular dependency appears.

**2. Cancellation:** The leak above is the defect. Otherwise, cancellation branches leave no holder and remove exactly one pending entry. A broadcast can win over cancellation and produce a successful acquisition; callers must release it. Mutex-protected channel capture/replacement prevents lost wakeups (`exclusion.go:138,158`). `OnceFunc` prevents duplicate release. A stale owner token cannot bypass exclusion: pointer equality fails after release clears `e.owner` (`exclusion.go:65,129`).

**3. Writer-preference clearing:** No separate defect found. With holder H, pending writer W, and blocked readers R1/R2, cancelling W removes its entry and broadcasts; both readers wake and can join H (`exclusion.go:118,158`). With two writers—even identical document IDs—each completion removes one matching entry (`exclusion.go:163`); the remaining count preserves writer preference. Readers correctly remain blocked while another writer is pending or owning.

**Verdict: SHIP WITH FIXES.** One verified holder leak requires correction. Static review only; no runtime reproduction or tests were run, and no files were changed.
tokens used
100,107
## Impact checked

Reviewed `ef377c8cc..57a32a8a0` on `lab/u2-exclusive`. CodeGraph caller results were checked against source; its unrelated `SlotLock.Exclusive` matches were excluded.

Production callers, with paths relative to `internal/ingestion/`:

| Changed symbol | Callers |
|---|---|
| `NewChildExclusion` | `service/fork_document.go:95` |
| `ChildExclusion.Shared` | `forkrun/sidecar.go:171,187,212`; `forkrun/enrich.go:241`; `forkrun/visualgraph.go:172` |
| `ChildExclusion.Exclusive`, `ProcessSidecar.ChildExclusion` | `forkrun/runner.go:287` |
| `wait`, `broadcast`, `dropPending`, `largeDocID` | Internal acquisition/release paths in `forkrun/exclusion.go` |
| `ProcessSidecar.Plan` | `forkrun/runner.go:322`; `forkrun/enrichment.go:818` |
| `ProcessSidecar.Canonical` | `forkrun/runner.go:470`, including the look-ahead callback |
| `ProcessSidecar.Index` | `forkrun/runner.go:744` |
| `ProcessSidecar.Enrich` | `forkrun/enrich.go:196` |
| `ProcessSidecar.VisualGraph` | `service/fork_visual_graph.go:347` |
| `Runner.Run` | `service/fork_document.go:249` |

**P1 — VERIFIED by source interleaving — [visualgraph.go:176](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/visualgraph.go:176): lease loss after successful Shared acquisition leaks the holder permanently.**

Concrete interleaving:

1. `Shared` appends the VisualGraph holder and returns its release function with `err == nil` ([exclusion.go:83](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/exclusion.go:83)).
2. Before VisualGraph evaluates its switch, the build lease cancels `ctx` with `errLeaseLost`.
3. `LeaseLost(ctx, nil)` returns true because it checks `context.Cause(ctx)` independently of `err` ([lease.go:60](/home/jo/rf/ragflow_go-excl/internal/ingestion/forkrun/lease.go:60)).
4. VisualGraph returns at line 178, bypassing `defer releaseShared()` at line 183.
5. A subsequent large Run adds a pending exclusive and waits forever on the leaked holder. Its pending entry also blocks new shared calls until that Run is cancelled. Cancelling it cannot remove the leaked holder.

The broadcast/cancellation select race provides another route: both channels become ready, `wait` selects the broadcast, Shared installs a holder, and the same lease-loss branch leaks it.

**Fix:** register the release immediately whenever Shared succeeds, before any subsequent lease-loss check. Merely checking cancellation inside Shared cannot eliminate cancellation between its return and the switch.

**1. Lock order/deadlock:** No additional lock-order cycle found. Index takes child Shared before vision and tenant leases (`sidecar.go:212,223,253`); Enrich before tenant (`enrich.go:241,286`); VisualGraph before `vgLease.acquire` takes tenant (`visualgraph.go:172,369`). None takes child Shared beneath either lease.

Concrete look-ahead interleaving: an ahead call holds its budget grant and slot, then waits behind a pending exclusive. Existing shared children finish and release; the large Run acquires exclusive. It needs no ahead slot because large documents disable look-ahead (`lookahead.go:83`), and budget entry never waits for grants (`budget.go:44`). Cancellation invokes `stop` → cancel → wait (`lookahead.go:307`); the blocked call returns and releases its slot/grant (`lookahead.go:263,280,283`). No circular dependency appears.

**2. Cancellation:** The leak above is the defect. Otherwise, cancellation branches leave no holder and remove exactly one pending entry. A broadcast can win over cancellation and produce a successful acquisition; callers must release it. Mutex-protected channel capture/replacement prevents lost wakeups (`exclusion.go:138,158`). `OnceFunc` prevents duplicate release. A stale owner token cannot bypass exclusion: pointer equality fails after release clears `e.owner` (`exclusion.go:65,129`).

**3. Writer-preference clearing:** No separate defect found. With holder H, pending writer W, and blocked readers R1/R2, cancelling W removes its entry and broadcasts; both readers wake and can join H (`exclusion.go:118,158`). With two writers—even identical document IDs—each completion removes one matching entry (`exclusion.go:163`); the remaining count preserves writer preference. Readers correctly remain blocked while another writer is pending or owning.

**Verdict: SHIP WITH FIXES.** One verified holder leak requires correction. Static review only; no runtime reproduction or tests were run, and no files were changed.
exit 0
