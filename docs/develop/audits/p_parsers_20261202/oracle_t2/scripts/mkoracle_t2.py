"""Write models.json and seed.json for one T2 oracle case from the lab rows (args: in-dir label), after
oracle_t1/scripts/mkoracle.py: blocks keyed by model name (two chat models share the chat-o instance), the chat block
is t2-chat, a chat2 block (t2-chat2) for O2, and two ranges (0, 12] and (12, 14] at the fork's 12-page task size."""
import json, subprocess, sys
indir, label = sys.argv[1], sys.argv[2]
cfg = json.load(open(f"{indir}/case.json"))
def q(sql):
    out = subprocess.run(["docker", "exec", "ragflow-go-stack-mysql-go-1", "sh", "-c",
        'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N -B -e "$0"', sql], capture_output=True, text=True, check=True).stdout
    return [line.split("\t") for line in out.strip().splitlines()]
T = cfg["tenant_id"]
rows = q("SELECT p.id, p.provider_name, i.id, i.instance_name, i.status, i.extra, m.id, m.model_name, m.model_type, m.status, m.extra "
         f"FROM tenant_model_provider p JOIN tenant_model_instance i ON i.provider_id=p.id JOIN tenant_model m ON m.instance_id=i.id WHERE p.tenant_id='{T}'")
block = {}
for pid, pname, iid, iname, istatus, iextra, mid, mname, mtype, mstatus, mextra in rows:
    block[mname] = {"provider": {"id": pid, "provider_name": pname, "tenant_id": T},
                    "instance": {"id": iid, "instance_name": iname, "provider_id": pid, "status": istatus, "extra": iextra, "api_key": "REDACTED"},
                    "model": {"id": mid, "model_name": mname, "provider_id": pid, "instance_id": iid, "model_type": int(mtype), "status": mstatus, "extra": mextra}}
emb = block["jinaai/jina-embeddings-v4"]
models = {"provider": emb["provider"], "instance": emb["instance"], "models": [emb["model"]],
          "chat": block["t2-chat"], "source": "lab MySQL ragflow_go (throwaway tenant t1-oracle), read-only SELECT"}
if cfg["models_chat2"]:
    models["chat2"] = block["t2-chat2"]
json.dump(models, open(f"{indir}/models.json", "w"), indent=1, sort_keys=True)
ut = q(f"SELECT llm_id, IFNULL(tenant_llm_id,''), img2txt_id, IFNULL(tenant_img2txt_id,'') FROM user_tenant WHERE tenant_id='{T}' AND role='owner'")[0] + [""] * 4
tenant = {"llm_id": ut[0], "embd_id": "", "asr_id": "", "img2txt_id": ut[2], "rerank_id": "", "vision_retrieval_id": "", "vision_rerank_id": ""}
if ut[1]: tenant["tenant_llm_id"] = ut[1]
if ut[3]: tenant["tenant_img2txt_id"] = ut[3]
it = q(f"SELECT id, pipeline_log_id FROM ingestion_task WHERE document_id='{cfg['doc_id']}' AND status IN ('COMPLETED','FAILED') ORDER BY create_time DESC LIMIT 1")[0]
spec = {"tenant_id": T, "kb_id": cfg["kb_id"], "doc_id": cfg["doc_id"], "user_id": cfg["user_id"], "user_tenant_id": "ffffffffffffffffffffffffffff0001",
        "file_id": "ffffffffffffffffffffffffffff0002", "f2d_id": "ffffffffffffffffffffffffffff0003", "kb_folder_id": "ffffffffffffffffffffffffffff0004",
        "kb_name": "oracle", "language": "English", "parser_id": "naive",
        "kb_parser_config": json.load(open(f"{indir}/kb_config.json")), "doc_parser_config": json.load(open(f"{indir}/doc_config.json")),
        "kb_embd_id": "jinaai/jina-embeddings-v4@jina-runtime@HuggingFace", "instance_name": "jina-runtime",
        "doc_name": "t2.pdf", "location": "t2.pdf", "pdf": "/oracle-in/source.pdf", "models_json": "/oracle-in/models.json",
        "model_base_url": "http://model-egress:18080", "tenant": tenant,
        "ranges": [{"from_page": 0, "to_page": 12}, {"from_page": 12, "to_page": 14}],
        "ingestion_task_id": it[0], "generation": it[1], "chat_base_url": "http://chat-stub:18090/v1",
        "chat_stub": {"url": "http://chat-stub:18090", "run": f"t2-{label}-oracle", "spec": cfg["stub"]}}
json.dump(spec, open(f"{indir}/seed.json", "w"), indent=1, sort_keys=True)
print("tenant", tenant, "identity", it, "chat2", bool(cfg["models_chat2"]))
