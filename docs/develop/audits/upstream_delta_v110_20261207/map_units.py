"""Assign every upstream commit v1.0.0..TIP to explorer units and go-live packages.

Usage: DELTA_TIP=<sha> python3 -B map_units.py <out_dir>   (2026-12-07 run: DELTA_TIP=43ee1ef65, the v1.1.0 tag)

Units partition the files for the explorers (first matching rule wins; every file gets exactly one unit).
Packages are the go-live read sets (a file may belong to several packages, or none). A commit belongs to every unit
and every package one of its files maps to. Outputs (all rewritten on every run; stale unit files are removed):
  commits_<unit>.tsv   sha, date, files_in_unit, overlap_files, packages, subject
  files_<unit>.txt
  commit_packages.tsv  sha, packages, units (every commit, including pathless ones)
  residual.txt         files no unit rule matched (must be empty)
"""
import collections
import glob
import os
import re
import subprocess
import sys

BASE, TIP = "v1.0.0", os.environ["DELTA_TIP"]

# Unit rules. Order matters: schema/migration and startup-reached files come before every name-based rule.
UNIT_RULES = [
    # P-SYNC sink and server before anything generic (review r1 F5).
    ("U2_SYNC", r"^internal/syncer/"),
    ("U2_SYNC", r"^internal/server/syncer/"),
    ("U2_SYNC", r"^internal/service/document/sync_document[^/]*$"),
    ("U2_SYNC", r"^internal/(service|handler|dao|entity|common)/[^/]*(connector|sync_task|sync_)[^/]*$"),
    # Migration chain, seeds and DAO infrastructure (review r1 F2, F4): before OUT and the name rules.
    ("U4_DEPLOY", r"^internal/dao/[^/]*(migration|seed|transaction|order_by|sqlite|mysql_datetime|stub|database)[^/]*$"),
    ("U4_DEPLOY", r"^internal/dao/transaction/"),
    # Startup-reached code inside otherwise out-of-scope areas (review r1 F3).
    ("U4_DEPLOY", r"^internal/ingestion/knowledge_compile/(consumer|service|publisher|stub)\.go$"),
    ("U4_DEPLOY", r"^internal/service/memory[^/]*\.go$"),
    # Canvas runtime that ingestion pipelines run on (review r1 F1).
    ("U1_PARSERS", r"^internal/agent/canvas/"),
    # Explicitly out of scope.
    ("OUT", r"^(web|docs|\.agents|\.github|desktop|test/e2e/opengauss|test/playwright|test/testcases|tools/machorename)/"),
    ("OUT", r"^(AGENTS|README|CLAUDE|cli)[^/]*\.md$"),
    ("OUT", r"^(uv\.lock|test/build_cpp_osx_architectures\.sh|tools/scripts/(build_windows|windows/).*)$"),
    ("OUT", r"^internal/(agent|agentic_rag|harness|cli|channels|desktop|webui|mcp)/"),
    ("OUT", r"^internal/server/desktop/"),
    ("OUT", r"^internal/ingestion/(knowledge_compile|compilation)/"),
    ("OUT", r"^internal/ingestion/component/knowledge_compiler/"),
    ("OUT", r"^internal/engine/(oceanbase|elasticsearch|opensearch|opengauss|infinity|vastbase|serenedb)/"),
    ("OUT", r"^internal/service/(youcom|wikisearch|graph)/"),
    ("OUT", r"^internal/(service|handler|dao)/(agent|canvas|chat_channel|skill|memory|search_app|mcp|wiki|compilation_template|knowledge_compile|user_canvas|dsl_version|langfuse|dify_retrieval|recent_apps|web_search_provider|opengauss)[^/]*$"),
    # U1 parsers (parse-time model transport includes the OCR provider model, review r1 F4).
    ("U1_PARSERS", r"^internal/entity/models/mistral_ocr[^/]*$"),
    ("U1_PARSERS", r"^internal/(parser|deepdoc|binding|tokenizer)/"),
    ("U1_PARSERS", r"^internal/server/deepdoc/"),
    ("U1_PARSERS", r"^internal/ingestion/(component|pipeline|mediacache|chunkcache)/"),
    # U3 chat, API-token surface, users/tenants, providers. Tokens are anchored on name boundaries (review r1 F4).
    ("U3_CHAT", r"^internal/entity/models/"),
    ("U3_CHAT", r"^conf/(models/|llm_factories)"),
    ("U3_CHAT", r"^internal/(service|handler|dao|entity)/(.*[_/])?(chat|bot|session|conversation|completion|api_token|api_for|ask|llm|tenant_llm|model|models|dialog|openai|citation|gold|user|tenant|auth|related_question|generator|load_prompt|providers)([_.][^/]*)?$"),
    ("U3_CHAT", r"^internal/router/"),
    ("U3_CHAT", r"^internal/(permission|modelcontext|forkanswer|forkquery|rag|retrievalaccount)/"),
    ("U3_CHAT", r"^internal/service/nlp/"),
    # U4 deployment stack, server, admin, schema, platform.
    ("U4_DEPLOY", r"^(docker|cmd|conf|helm|deps|tools)/"),
    ("U4_DEPLOY", r"^(build\.sh|go\.mod|go\.sum|Dockerfile[^/]*|\.env[^/]*|Makefile|\.dockerignore|\.gitignore)$"),
    ("U4_DEPLOY", r"^internal/(server|admin|entity|storage|observability|common|utility|docguard|compliance)/"),
    ("U4_DEPLOY", r"^internal/development\.md$"),
    ("U4_DEPLOY", r"^internal/engine/(nats|kvrocks)/"),
    ("U4_DEPLOY", r"^internal/(service|handler)/(.*[_/])?(system|error|pagination|sse|components|stub|tier|admin_client|test_helpers|helper_convergence|sorted_keys|regexp_bench|resolve_tier|delete_version|pipeline_params|ingest_identity)([_.][^/]*)?$"),
    ("U4_DEPLOY", r"^internal/handler/components_testpkg/"),
    # U5 ingestion core, engine, documents, datasets, chunks, files.
    ("U5_INGEST", r"^internal/ingestion/"),
    ("U5_INGEST", r"^internal/engine/"),
    ("U5_INGEST", r"^internal/progressstore/"),
    ("U5_INGEST", r"^internal/service/(document|dataset|chunk|file|nav|billing|datasetversion|chunkversion)/"),
    ("U5_INGEST", r"^internal/(service|handler|dao)/[^/]*$"),
    ("U5_INGEST", r"^test/api/"),
]

# Package read sets: code the package will write or call (recheck_20261123.md go-live rows). Not exclusive.
PACKAGES = {
    "P-PARSERS": [
        r"^internal/(parser|deepdoc|binding)/", r"^internal/server/deepdoc/",
        r"^internal/ingestion/(component|pipeline|mediacache|chunkcache)/", r"^internal/agent/canvas/",
        r"^internal/entity/models/mistral_ocr", r"^internal/dao/canvas_template_seed",
        r"^internal/service/document/document_parse", r"^internal/ingestion/(task|service)/",
    ],
    "P-SYNC": [
        r"^internal/syncer/", r"^internal/server/syncer/", r"^internal/service/document/sync_document",
        r"^internal/(service|handler|dao|entity|common)/[^/]*(connector|sync_task|sync_)",
    ],
    "P-RFCHAT": [
        r"^internal/router/",
        r"^internal/(service|handler|dao|entity)/(.*[_/])?(chat|session|conversation|completion|api_token|api_for|auth|user|tenant|citation|gold)([_.][^/]*)?$",
        r"^internal/(handler|service)/[^/]*(dataset|document)[^/]*$", r"^internal/service/(dataset|document)/",
    ],
    "P-XLANG": [
        r"^internal/service/chat_(fork|pipeline|session)", r"^internal/(forkanswer|forkquery|modelcontext)/",
        r"^internal/entity/models/", r"^conf/(models/|llm_factories)", r"^internal/handler/providers",
        r"^internal/service/(.*[_/])?(llm|tenant_llm|model)([_.][^/]*)?$",
    ],
    "P-DEPLOY": [
        r"^(docker|cmd|conf|deps)/", r"^(build\.sh|go\.mod|go\.sum|Dockerfile[^/]*|\.dockerignore)$",
        r"^internal/(server|admin|storage|observability)/", r"^internal/entity/[^/]*$",
        r"^internal/dao/[^/]*(migration|seed|database)", r"^internal/engine/(nats|kvrocks|qdrant)/",
        r"^internal/ingestion/knowledge_compile/(consumer|service|publisher|stub)\.go$",
        r"^internal/service/memory[^/]*\.go$",
    ],
}

UNITS = [(u, re.compile(r)) for u, r in UNIT_RULES]
PKG = {p: [re.compile(r) for r in rs] for p, rs in PACKAGES.items()}


def unit_of(path):
    for u, rx in UNITS:
        if rx.search(path):
            return u
    return "RESIDUAL"


def packages_of(path):
    return sorted(p for p, rxs in PKG.items() if any(rx.search(path) for rx in rxs))


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def main(out):
    for stale in glob.glob(f"{out}/commits_*.tsv") + glob.glob(f"{out}/files_*.txt"):
        os.remove(stale)
    log = git("log", "--no-merges", "--name-only", "--format=@@%h\t%ad\t%s", "--date=short", f"{BASE}..{TIP}")
    commits, cur = [], None
    for line in log.splitlines():
        if line.startswith("@@"):
            sha, date, subj = line[2:].split("\t", 2)
            cur = {"sha": sha, "date": date, "subj": subj, "files": []}
            commits.append(cur)
        elif line.strip() and cur is not None:
            cur["files"].append(line.strip())
    both = set(open(f"{out}/both.txt").read().split())
    by_unit = collections.defaultdict(list)
    files_by_unit = collections.defaultdict(set)
    with open(f"{out}/commit_packages.tsv", "w") as cp:
        cp.write("sha\tdate\tpackages\tunits\tfiles\tsubject\n")
        for c in commits:
            units = collections.Counter(unit_of(f) for f in c["files"])
            pk = sorted({p for f in c["files"] for p in packages_of(f)})
            cp.write(f"{c['sha']}\t{c['date']}\t{','.join(pk) or '-'}\t{','.join(sorted(units)) or 'PATHLESS'}\t{len(c['files'])}\t{c['subj']}\n")
            for f in c["files"]:
                files_by_unit[unit_of(f)].add(f)
            for u in units:
                mine = [f for f in c["files"] if unit_of(f) == u]
                ov = sorted(f for f in mine if f in both)
                upk = sorted({p for f in mine for p in packages_of(f)})
                by_unit[u].append((c["sha"], c["date"], len(mine), len(ov), ";".join(ov), ",".join(upk) or "-", c["subj"]))
    for u, rows in by_unit.items():
        with open(f"{out}/commits_{u}.tsv", "w") as fh:
            fh.write("sha\tdate\tfiles_in_unit\toverlap_files\toverlap\tpackages\tsubject\n")
            for r in rows:
                fh.write("\t".join(map(str, r)) + "\n")
        with open(f"{out}/files_{u}.txt", "w") as fh:
            fh.write("\n".join(sorted(files_by_unit[u])) + "\n")
    pathless = [c["sha"] for c in commits if not c["files"]]
    merges = git("rev-list", "--merges", "--count", f"{BASE}..{TIP}").strip()
    print(f"non-merge commits {len(commits)} (pathless {len(pathless)}: {' '.join(pathless)}), merge commits {merges}")
    for u in sorted(by_unit):
        print(f"{u:12} commits {len(by_unit[u]):4}  files {len(files_by_unit[u]):5}  overlap-files {len(files_by_unit[u] & both):4}")
    pkc = collections.Counter(p for c in commits for p in {p for f in c["files"] for p in packages_of(f)})
    for p in PACKAGES:
        print(f"{p:10} commits {pkc[p]:4}")
    res = sorted(files_by_unit.get("RESIDUAL", ()))
    with open(f"{out}/residual.txt", "w") as fh:
        fh.write("\n".join(res) + ("\n" if res else ""))
    print("residual files:", len(res), " ".join(res[:20]))


if __name__ == "__main__":
    main(sys.argv[1])
