"""Gate V oracle: write seed.json (the recording's input spec) for one range.

Host or container, standard library only. The ids are the designated lab
document's, so unit ids and chunk ids are comparable. Example (smoke):

    python make_spec.py --out seed.json --pdf /oracle-in/source.pdf --doc-name smoke.pdf \
        --tenant-id <32 hex> --kb-id <32 hex> --doc-id <32 hex> \
        --doc-config doc_config.json --kb-config kb_config.json --from-page 0 --to-page 3 \
        --ingestion-task-id <lab ingestion task id> --generation <lab pipeline_log_id>

--from-page/--to-page are the fork task's 0-based window (pages (from, to]); the lab plan's range for
O2 pages 97-108 is 96..108. --ingestion-task-id and --generation are the run identity the Go replay
will use, so the oracle's task id equals the lab's ledger id (Go runner.ledgerID).
"""
import argparse
import json
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--pdf", required=True, help="path of the source PDF as the runner sees it (/oracle-in/...)")
    parser.add_argument("--models-json", default="/oracle-in/models.json")
    parser.add_argument("--doc-name", required=True)
    parser.add_argument("--location", help="storage key of the source (default: the document name)")
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--kb-id", required=True)
    parser.add_argument("--doc-id", required=True)
    parser.add_argument("--kb-name", default="oracle")
    parser.add_argument("--language", default="English")
    parser.add_argument("--parser-id", default="naive", help="the parser_id the lab sends the fork (Go stores a naive dataset as general; the seam sends naive)")
    parser.add_argument("--doc-config", required=True, help="JSON file: the document's parser_config (lab fork_document_config)")
    parser.add_argument("--kb-config", required=True, help="JSON file: the dataset's parser_config (lab fork_dataset_profile)")
    parser.add_argument("--kb-embd-id", default="jinaai/jina-embeddings-v4@default@HuggingFace",
                        help="knowledgebase.embd_id (model@instance@provider); the instance must match the seeded instance name")
    parser.add_argument("--instance-name", help="override the seeded instance name (default: production's)")
    parser.add_argument("--model-base-url", default="http://model-egress:18080")
    parser.add_argument("--from-page", type=int, default=0)
    parser.add_argument("--to-page", type=int, default=0)
    parser.add_argument("--ingestion-task-id", required=True)
    parser.add_argument("--generation", required=True)
    parser.add_argument("--ordinal", type=int, default=0)
    parser.add_argument("--ranges", help="Gate T: several fork task windows 'from:to,from:to' (0-based, pages (from, to]); "
                                         "ordinals are their positions; replaces --from-page/--to-page")
    parser.add_argument("--llm-id", default="", help="the tenant's llm_id (the chat model ref); models.json must then carry a 'chat' block")
    parser.add_argument("--chat-base-url", default="http://chat-stub:18090/v1")
    parser.add_argument("--chat-stub-run", help="Gate T: label of the chat stub run bracketing the recording")
    parser.add_argument("--chat-stub-spec", default="{}", help="JSON: the stub run spec {mode, fail, fixtures}")
    parser.add_argument("--chat-stub-url", default="http://chat-stub:18090")
    args = parser.parse_args()
    new_id = lambda: uuid.uuid4().hex
    spec = {
        "tenant_id": args.tenant_id, "kb_id": args.kb_id, "doc_id": args.doc_id,
        "user_id": new_id(), "user_tenant_id": new_id(), "file_id": new_id(), "f2d_id": new_id(), "kb_folder_id": new_id(),
        "kb_name": args.kb_name, "language": args.language, "parser_id": args.parser_id,
        "kb_parser_config": json.load(open(args.kb_config)), "doc_parser_config": json.load(open(args.doc_config)),
        "kb_embd_id": args.kb_embd_id, "doc_name": args.doc_name, "location": args.location or args.doc_name, "pdf": args.pdf,
        "models_json": args.models_json, "model_base_url": args.model_base_url,
        # The lab tenant row's model columns are empty: the dataset carries its models (lab: tenant b6d5c4fe...).
        "tenant": {"llm_id": args.llm_id, "embd_id": "", "asr_id": "", "img2txt_id": "", "rerank_id": "", "vision_retrieval_id": "",
                   "vision_rerank_id": ""},
        "from_page": args.from_page, "to_page": args.to_page,
        "ingestion_task_id": args.ingestion_task_id, "generation": args.generation, "ordinal": args.ordinal,
    }
    if args.instance_name:
        spec["instance_name"] = args.instance_name
    if args.ranges:
        spec["ranges"] = [{"from_page": int(a), "to_page": int(b)} for a, b in (r.split(":") for r in args.ranges.split(","))]
    spec["chat_base_url"] = args.chat_base_url
    if args.chat_stub_run:
        spec["chat_stub"] = {"url": args.chat_stub_url, "run": args.chat_stub_run, "spec": json.loads(args.chat_stub_spec)}
    json.dump(spec, open(args.out, "w"), indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
