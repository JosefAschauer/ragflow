"""Gate D6: write a complete fork_document_config row (plan v3.1, B2).

fork_document_config replaces the profile parser_config, so every scenario
writes the fork's naive defaults (fork-naive-defaults.json, captured verbatim
from the vendored get_parser_config("naive", None) with VISION_SPARSE_MODE and
VISION_SPARSE_MODEL unset) plus its own keys. Prints SQL for the lab MySQL.

    python3 d6_config.py <doc_id> <kb_id> '<overrides json>' | <lab mysql>
"""
import json
import sys
import time
from pathlib import Path


def merged(overrides):
    config = json.loads((Path(__file__).parent / "fork-naive-defaults.json").read_text())
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(config.get(key), dict):
            config[key] = {**config[key], **value}
        else:
            config[key] = value
    return config


def sql_string(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


if __name__ == "__main__":
    doc_id, kb_id, overrides = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
    now = int(time.time() * 1000)
    config = json.dumps(merged(overrides), sort_keys=True, ensure_ascii=False)
    print(f"REPLACE INTO fork_document_config (doc_id, kb_id, parser_config, create_time, create_date, update_time, update_date) "
          f"VALUES ({sql_string(doc_id)}, {sql_string(kb_id)}, {sql_string(config)}, {now}, NOW(3), {now}, NOW(3));")
