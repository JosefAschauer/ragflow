import csv
S = "/tmp/claude-1000/s/451195747235/scratchpad/"
rows = list(csv.DictReader(open(S + "hunks.tsv"), delimiter="\t"))
G1 = ("cmd/", "build.sh", "go.mod", "docker/", "AGENTS.md", "internal/server/", "internal/admin/server.go",
      "internal/admin/service.go", "internal/dao/database.go", "internal/entity/types.go", "internal/entity/document.go",
      "internal/common/status_message.go", "internal/storage/")
G3 = ("internal/service/chat", "internal/handler/chat_session.go", "internal/service/citation.go", "internal/service/nlp/",
      "internal/service/ask_service.go", "internal/service/agent.go", "internal/agent/", "internal/agentic_rag/",
      "internal/handler/dify_retrieval_handler.go", "internal/service/chunk", "internal/service/user_delete",
      "internal/admin/user_delete_test.go", "internal/dao/mysql_session", "internal/common/metadata_utils",
      "internal/utility/metadata.go", "internal/handler/error.go", "internal/service/datasetartifact/",
      "internal/engine/serenedb/")
groups = {"G1": [], "G2": [], "G3": [], "G4": []}
for r in rows:
    f = r["file"]
    if f.startswith("web/"):
        g = "G4"
    elif f == "AGENTS.md" or any(f.startswith(p) for p in G1):
        g = "G1"
    elif any(f.startswith(p) for p in G3):
        g = "G3"
    else:
        g = "G2"
    groups[g].append(r)
for g, rs in groups.items():
    with open(S + f"group_{g}.txt", "w") as fh:
        for r in rs:
            fh.write(f"{r['file']}\t{r['kind']}\thunks={r['hunks']}\tlab_lines={r['lab_lines']}\ttag_lines={r['tag_lines']}\n")
    print(g, len(rs), sum(int(r["hunks"]) for r in rs), sum(int(r["lab_lines"]) for r in rs))
