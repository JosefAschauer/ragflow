"""Assign every upstream commit v1.0.0..TIP to explorer units and go-live packages.

Usage: DELTA_TIP=<sha> python3 -B map_units.py <out_dir>   (run from the repository root;
       2026-12-07 run: DELTA_TIP=43ee1ef65, the v1.1.0 tag)

Units partition the files for the explorers (first matching rule wins; every file gets exactly one unit).
Packages are the go-live read sets (a file may belong to several packages, or none). A commit belongs to every unit
and every package one of its files maps to. Outputs (all rewritten on every run; stale unit files are removed):
  both.txt             files changed on both sides: diff v1.0.0..HEAD ∩ diff v1.0.0..TIP (tree diffs)
  merge_tree_conflicts.txt  conflict paths of `git merge-tree --write-tree HEAD TIP` (paths only, no tree OID)
  commits_<unit>.tsv   sha, date, files_in_unit, overlap_files, packages, subject
  files_<unit>.txt
  commit_packages.tsv  sha, packages, units (every commit, including pathless ones)
  residual.txt         files no unit rule matched (must be empty)
  register_paths.tsv   per U6 row and cited path (input u6_rows.tsv): presence on HEAD, v1.0.0 and TIP, upstream
                       commit count v1.0.0..TIP (n/a for vision_sidecar/ paths, which upstream does not carry)
Exits 1 when the residual is not empty or v1.0.0..TIP holds a merge commit, after writing every output.
"""
import collections
import glob
import os
import re
import subprocess
import sys

BASE = "v1.0.0"

# Unit rules. Order matters: schema/migration and startup-reached files come before every name-based rule.
UNIT_RULES = [
    # P-SYNC sink and server before anything generic (review r1 F5).
    ("U2_SYNC", r"^internal/syncer/"),
    ("U2_SYNC", r"^internal/server/syncer/"),
    ("U2_SYNC", r"^internal/service/document/sync_document[^/]*$"),
    ("U2_SYNC", r"^internal/(service|handler|dao|entity|common)/[^/]*(connector|sync_task|sync_)[^/]*$"),
    # Upstream moved service/dataset_artifact_service.go into this directory after f4ffbe063 (2026-12-07 design r3):
    # same unit as the flat file, before the name rules that would split it (stub, test_helpers).
    ("U5_INGEST", r"^internal/service/datasetartifact/"),
    # Directories new after f4ffbe063 (D1 residual, 2026-12-07), each mapped like its nearest 12-01 precedent:
    # the migration runner (18b1637b0) like dao/*migration*; ingestprogress (1b350c4c5) is internal/progressstore/
    # relocated; license (1e3eba31d) is platform code like common/.
    ("U4_DEPLOY", r"^internal/migration/"),
    ("U5_INGEST", r"^internal/service/ingestprogress/"),
    ("U4_DEPLOY", r"^internal/license/"),
    ("OUT", r"^(plugins|sdk)/"),
    ("OUT", r"^(pyproject\.toml|test/README\.md)$"),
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
        r"^internal/service/datasetartifact/",
    ],
    "P-XLANG": [
        r"^internal/service/chat_(fork|pipeline|session)", r"^internal/(forkanswer|forkquery|modelcontext)/",
        r"^internal/entity/models/", r"^conf/(models/|llm_factories)", r"^internal/handler/providers",
        r"^internal/service/(.*[_/])?(llm|tenant_llm|model)([_.][^/]*)?$",
    ],
    "P-DEPLOY": [
        r"^(docker|cmd|conf|deps)/", r"^(build\.sh|go\.mod|go\.sum|Dockerfile[^/]*|\.dockerignore)$",
        r"^internal/(server|admin|storage|observability)/", r"^internal/entity/[^/]*$",
        r"^internal/dao/[^/]*(migration|seed|database)", r"^internal/migration/",
        r"^internal/engine/(nats|kvrocks|qdrant)/",
        r"^internal/ingestion/knowledge_compile/(consumer|service|publisher|stub)\.go$",
        r"^internal/service/memory[^/]*\.go$",
    ],
}

# Paths whose package set is fixed, whatever the name rules above match (2026-12-07 design r3: the datasetartifact/
# directory belongs to P-RFCHAT only, like the flat dataset_artifact_service.go it replaces).
PKG_ONLY = [(re.compile(r"^internal/service/datasetartifact/"), ["P-RFCHAT"])]

UNITS = [(u, re.compile(r)) for u, r in UNIT_RULES]
PKG = {p: [re.compile(r) for r in rs] for p, rs in PACKAGES.items()}


def unit_of(path):
    for u, rx in UNITS:
        if rx.search(path):
            return u
    return "RESIDUAL"


def packages_of(path):
    for rx, pk in PKG_ONLY:
        if rx.search(path):
            return list(pk)
    return sorted(p for p, rxs in PKG.items() if any(rx.search(path) for rx in rxs))


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def write_both(out, tip):
    # --no-renames: a lab-edited file that upstream renamed counts on both sides (its old path is an upstream delete);
    # with rename detection it was missing (D2 U4_DEPLOY_3: internal/admin/user_delete.go -> service/user_delete.go).
    lab = set(git("diff", "--no-renames", "--name-only", BASE, "HEAD").split())
    up = set(git("diff", "--no-renames", "--name-only", BASE, tip).split())
    with open(f"{out}/both.txt", "w") as fh:
        fh.write("\n".join(sorted(lab & up)) + "\n")


def write_conflicts(out, tip):
    # Exit 0 = clean merge, 1 = conflicts; anything else is a failure. Line 1 is the tree OID.
    p = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", tip],
                       capture_output=True, text=True)
    if p.returncode not in (0, 1):
        sys.exit(f"git merge-tree exit {p.returncode}: {p.stderr.strip()}")
    paths = [l for l in p.stdout.splitlines()[1:] if l.strip()]
    with open(f"{out}/merge_tree_conflicts.txt", "w") as fh:
        fh.write("\n".join(paths) + ("\n" if paths else ""))
    return len(paths)


def exists(rev, path):
    return subprocess.run(["git", "cat-file", "-e", f"{rev}:{path}"], capture_output=True).returncode == 0


def write_register_paths(out, tip):
    # Input u6_rows.tsv: id, class, reach, cited_path (one line per cited path; '-' when the row cites none).
    src = f"{out}/u6_rows.tsv"
    if not os.path.exists(src):
        print("register_paths.tsv: no u6_rows.tsv, skipped")
        return
    rows = [l.rstrip("\n").split("\t") for l in open(src) if l.strip() and not l.startswith("#")][1:]
    with open(f"{out}/register_paths.tsv", "w") as fh:
        fh.write(f"# U6 rows: {len({r[0] for r in rows})}, tip {tip}\n")
        fh.write("id\tclass\treach\tcited_path\tlab_exists\tin_v1.0.0\tin_tip\tup_commits_v1..tip\n")
        for rid, cls, reach, path in rows:
            if path == "-":
                fh.write(f"{rid}\t{cls}\t{reach}\t-\t-\t-\t-\t-\n")
                continue
            n = "n/a" if path.startswith("vision_sidecar/") else len(
                git("log", "--no-merges", "--format=%h", f"{BASE}..{tip}", "--", path).split())
            fh.write(f"{rid}\t{cls}\t{reach}\t{path}\t{exists('HEAD', path)}\t{exists(BASE, path)}\t"
                     f"{exists(tip, path)}\t{n}\n")
    print(f"register_paths.tsv: {len({r[0] for r in rows})} rows, {len(rows)} paths")


def main(out):
    tip = os.environ["DELTA_TIP"]
    for stale in glob.glob(f"{out}/commits_*.tsv") + glob.glob(f"{out}/files_*.txt"):
        os.remove(stale)
    write_both(out, tip)
    nconf = write_conflicts(out, tip)
    write_register_paths(out, tip)
    # --no-renames: a rename lists both paths, so a renamed lab-edited file still counts as overlap (D2 U2_SYNC,
    # 682b80f7d: internal/server/syncer/server.go was missing from its overlap with rename detection on).
    log = git("log", "--no-merges", "--no-renames", "--abbrev=9", "--name-only", "--format=@@%h\t%ad\t%s", "--date=short",
              f"{BASE}..{tip}")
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
    merges = git("rev-list", "--merges", "--count", f"{BASE}..{tip}").strip()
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
    print(f"both {len(both)}, merge-tree conflicts {nconf}")
    if res or merges != "0":
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1])
