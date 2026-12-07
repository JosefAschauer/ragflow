"""Per-package WRITE sets (files the go-live items edit, cited from readiness_plan.md section 2) vs upstream.

Usage: python3 -B write_sets.py <out_dir>   (run from the repository root)
For each package: lab files in the write set, those changed upstream since v1.0.0, those in the trial-merge conflict
list, and the "replaces" commits (merged.tsv) whose files touch the write set.
"""
import csv, fnmatch, os, subprocess, sys
out = sys.argv[1]
WRITE = {
    # WP4: lift cross_languages (chat_fork.go forkRefusals :325-346, :392), vendored dialog_service, https egress.
    "P-XLANG": ["internal/service/chat_fork.go", "internal/service/chat_fork_stream.go", "internal/forkanswer/*",
                "vision_sidecar/canonical_answer.py", "vision_sidecar/canonical_query.py", "docker/compose.go-*.yml",
                # U1-U2 merge 4646465c4 and U3-N 9d7213196 (compose.go-app.yml, compose.go-egress.yml): all inside
                # the globs above, so no new entry.
                ],
    # WP5: /chats/:id/completions alias, API-token session user_id, rf-chat-go instance.
    "P-RFCHAT": ["internal/router/router.go", "internal/handler/chat_session.go", "internal/service/chat_session.go",
                 "internal/handler/api_token*.go", "internal/service/api_token*.go", "docker/compose.go-*.yml"],
    # WP6: parse-time transport, branch admission (canonical_plan.py:385-418), fork_routes pipeline_id, builtin chunkers.
    "P-PARSERS": ["vision_sidecar/canonical_plan.py", "vision_sidecar/canonical.py", "vision_sidecar/canonical_bootstrap.py",
                  "internal/ingestion/forkrun/*", "internal/forksettings/*", "internal/service/dataset/fork_routes.go",
                  "internal/ingestion/pipeline/builtin_registry.go", "internal/ingestion/service/fork_document.go",
                  # T1 merge 28ea0b41b and T2 merge ae6482b4a (non-test code files outside the entries above).
                  "internal/visioncanonical/*", "internal/forkquery/route/models.go", "internal/forkquery/route/route.go",
                  "internal/forkeval/abstain/command.go", "internal/ingestion/service/doc_state.go",
                  "vision_sidecar/canonical_admit.py", "vision_sidecar/canonical_index.py",
                  # T3a merge b7e6827b4 (image_model egress and config).
                  "internal/server/api/fork_admission.go", "internal/server/config/fork_sidecar_config.go",
                  "docker/compose.go-app.yml", "docker/compose.go-app.image-cloud.yml", "docker/compose.go-egress.yml",
                  "docker/config_go/service_conf.go-lab.yaml.tmpl",
                  # RC-408 lab port, merge a481822de on the p-parsers branch.
                  "internal/deepdoc/parser/pdf/layout/layout.go",
                  "internal/deepdoc/parser/pdf/layout/text_layer_space.go"],
    # WP11: syncer into fork datasets (admit pool), orphan reaper; RC-68 (dao/sync_task.go).
    "P-SYNC": ["internal/syncer/*", "internal/syncer/connector/*", "internal/ingestion/forkrun/admit.go",
               "internal/service/document/sync_document.go", "internal/dao/sync_task.go",
               "internal/server/syncer/*"],
    # WP13: production compose, owned services, forwarders, --migrate procedure, backup/restore.
    "P-DEPLOY": ["docker/*", "cmd/ragflow_server.go", "internal/server/bootstrap/*", "build.sh"],
}
lab = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout.split()
up = set(open(f"{out}/both.txt").read().split()) | set(
    subprocess.run(["git", "diff", "--name-only", "v1.0.0", os.environ["DELTA_TIP"]], capture_output=True, text=True, check=True).stdout.split())
conf = {l.strip() for l in open(f"{out}/merge_tree_conflicts.txt") if l.strip()}  # paths only (map_units.py)
rows = list(csv.DictReader(open(f"{out}/merged.tsv"), delimiter="\t"))
yes = {r["sha"] for r in rows if r["replaces"] == "yes"}
def files(sha):
    return subprocess.run(["git", "show", "--name-only", "--format=", sha], capture_output=True, text=True, check=True).stdout.split()
yes_files = {s: set(files(s)) for s in yes}
for p, pats in WRITE.items():
    ws = sorted({f for f in lab for pat in pats if fnmatch.fnmatch(f, pat)} | {pat for pat in pats if "*" not in pat})
    ch = [f for f in ws if f in up]
    cf = [f for f in ws if f in conf]
    ys = sorted(s for s, fs in yes_files.items() if fs & set(ws))
    print(f"{p}: write-set {len(ws)} files; changed upstream {len(ch)}; trial-merge conflicts {len(cf)}; replaces commits {ys or 'none'}")
    for f in ch:
        print(f"   upstream-changed: {f}{'  [CONFLICT]' if f in cf else ''}")
