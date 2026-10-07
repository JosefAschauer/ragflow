"""Gate V oracle: read the model rows the recording needs from production, read-only.

Host-side helper (not run inside the oracle). It issues SELECT statements only,
through `docker exec` into rf-mysql-1, and writes one JSON file with the provider,
instance and model rows of one (provider, instance, model) triple. The instance
`api_key` is replaced by the placeholder REDACTED (the oracle substitutes the lab
key file), and no other column is a credential. Production is never written.

    python3 prod_models_export.py --tenant <production tenant id> --provider HuggingFace \
        --instance default --model jinaai/jina-embeddings-v4 --out models.json
"""
import argparse
import json
import subprocess
import sys

CONF_PASSWORD_CMD = ("sed -n '/^mysql/,/^$/p' /ragflow/conf/service_conf.yaml | grep password | "
                     "sed -E \"s/.*password: *'?([^']*)'?.*/\\1/\"")


def select(query):
    if not query.lstrip().lower().startswith("select"):
        raise SystemExit("refused: production access is read-only (SELECT only)")
    password = subprocess.run(["docker", "exec", "ragflow_test", "sh", "-c", CONF_PASSWORD_CMD],
                              check=True, capture_output=True, text=True).stdout.strip()
    done = subprocess.run(["docker", "exec", "-i", "-e", "MYSQL_PWD=" + password, "rf-mysql-1", "mysql", "-uroot",
                           "rag_flow", "--batch", "--raw", "-N", "-e", query],
                          capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("production read failed: " + done.stderr.replace(password, "***")[:500])
    return [json.loads(line) for line in done.stdout.splitlines() if line.strip()]


def quote(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--instance", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    provider = select("SELECT JSON_OBJECT('id', id, 'provider_name', provider_name, 'tenant_id', tenant_id) "
                      "FROM tenant_model_provider WHERE tenant_id=%s AND provider_name=%s" % (quote(args.tenant), quote(args.provider)))
    if len(provider) != 1:
        raise SystemExit("expected one provider row, got %d" % len(provider))
    pid = provider[0]["id"]
    instance = select("SELECT JSON_OBJECT('id', id, 'instance_name', instance_name, 'provider_id', provider_id, "
                      "'status', status, 'extra', extra, 'api_key_present', api_key <> '') "
                      "FROM tenant_model_instance WHERE provider_id=%s AND instance_name=%s" % (quote(pid), quote(args.instance)))
    if len(instance) != 1:
        raise SystemExit("expected one instance row, got %d" % len(instance))
    models = select("SELECT JSON_OBJECT('id', id, 'model_name', model_name, 'provider_id', provider_id, 'instance_id', instance_id, "
                    "'model_type', model_type, 'status', status, 'extra', extra) FROM tenant_model "
                    "WHERE provider_id=%s AND instance_id=%s AND model_name=%s" % (quote(pid), quote(instance[0]["id"]), quote(args.model)))
    if not models:
        raise SystemExit("no model rows for %s" % args.model)
    # The key itself is never read: only whether production had one.
    instance[0]["api_key"] = "REDACTED"
    json.dump({"source": "production rf-mysql-1/rag_flow, read-only SELECT", "provider": provider[0], "instance": instance[0],
               "models": models}, open(args.out, "w"), indent=1, sort_keys=True)
    print("wrote", args.out, "models:", [(m["id"], m["model_type"], m["extra"]) for m in models], file=sys.stderr)


if __name__ == "__main__":
    main()
