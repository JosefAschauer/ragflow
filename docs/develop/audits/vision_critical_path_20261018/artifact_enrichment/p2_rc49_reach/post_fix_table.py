"""Table of post_fix.jsonl: python3 -B post_fix_table.py [names.tsv] (doc id, dataset, name; default docs.tsv, ids only)."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
names = {}
for line in Path(sys.argv[1] if len(sys.argv) > 1 else HERE / "docs.tsv").read_text().splitlines():
    parts = line.split("\t")
    names[parts[0]] = parts[-1][:34] if len(parts) > 2 else parts[0][:8]
cols = ("found", "stored", "text_before", "text_after", "chunks", "objects", "sum_jpeg_mib", "max_jpeg_mib",
        "encode_fail", "in_table", "inline", "longest_empty_run", "decoded_mib", "rss_peak_mib")
short = ("found", "stored", "txt_bef", "txt_aft", "chunks", "objects", "sumMiB", "maxMiB", "encF", "inTab", "inline",
         "emptyRun", "decMiB", "rssMiB")
print(f"{'book':34} " + " ".join(f"{c:>8}" for c in short) + "  captions alt/title/fig/prec/empty  not_stored")
rows = [json.loads(line) for line in (HERE / "post_fix.jsonl").read_text().splitlines()]
for row in sorted(rows, key=lambda r: -r.get("found", 0)):
    if "error" in row:
        print(f"{names.get(row['doc'], row['doc']):34} ERROR {row['error'][:120]}")
        continue
    cap = row["captions"]
    print(f"{names.get(row['doc'], row['doc'][:8]):34} " + " ".join(f"{row[c]:>8}" for c in cols)
          + f"  {cap['alt']}/{cap['title']}/{cap['figcaption']}/{cap['preceding']}/{cap['empty']}  {row['not_stored'] or ''}")
ok = [r for r in rows if "error" not in r]
print(f"books {len(rows)}, errors {len(rows) - len(ok)}; images found {sum(r['found'] for r in ok)}, "
      f"stored {sum(r['stored'] for r in ok)}; max aggregate {max(r['sum_jpeg_mib'] for r in ok)} MiB, "
      f"max objects {max(r['objects'] for r in ok)}, max chunks {max(r['chunks'] for r in ok)}, "
      f"encode failures {sum(r['encode_fail'] for r in ok)}, max peak RSS {max(r['rss_peak_mib'] for r in ok)} MiB")
