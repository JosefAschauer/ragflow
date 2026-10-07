"""Emit golden vision unit ids computed by the vendored fork code.

Usage: python gen_unit_ids.py OUT.json [VENDOR_ROOT]

`_parse_chunk_source_blocks` is extracted from the vendored task_executor.py
source with ast and executed unchanged (the module itself pulls the whole
service stack). The three id expressions are asserted to be present verbatim
in the vendored source before they are mirrored here.
"""
import ast
import json
import re
import sys
import uuid
from collections import defaultdict

import xxhash

out_path = sys.argv[1]
root = sys.argv[2] if len(sys.argv) > 2 else "/sidecar/vendor"
te_src = open(f"{root}/rag/svr/task_executor.py", encoding="utf-8").read()
qd_src = open(f"{root}/rag/utils/qdrant_conn.py", encoding="utf-8").read()

for snippet in (
    'f"vision::{task[\'doc_id\']}::{page_num}".encode(',
    'f"vision::{task[\'doc_id\']}::region::{chunk[\'id\']}".encode("utf-8", "surrogatepass")',
    'f"vision::{task[\'doc_id\']}::block::{chunk_id}::{block.get(\'id\')}::{page_num}".encode(',
):
    assert snippet in te_src, snippet
assert 'str(uuid5(NAMESPACE_URL, f"ragflow:{external_id}"))' in qd_src

tree = ast.parse(te_src)
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_parse_chunk_source_blocks")
ns = {"json": json, "re": re}
exec(compile(ast.Module([fn], []), "task_executor.py", "exec"), ns)
parse_blocks = ns["_parse_chunk_source_blocks"]


def h(s):
    return xxhash.xxh64(s.encode("utf-8", "surrogatepass")).hexdigest()


def expected(doc_id, from_page, to_page, chunks):
    ids = set()
    for page_num in range(from_page, to_page):
        ids.add(h(f"vision::{doc_id}::{page_num + 1}"))
    for chunk in chunks:
        chunk_id = chunk["id"]
        ids.add(h(f"vision::{doc_id}::region::{chunk_id}"))
        try:
            blocks = parse_blocks(chunk)
        except TypeError:
            # json.loads gave a scalar (int/float/bool/None): enumerate() raises
            # and the fork fails the task; the superset admits no structural ids.
            blocks = []
        for block in blocks:
            pages = defaultdict(list)
            for pos in block.get("positions") or []:
                pages[int(pos[0])].append(pos)
            for page_num in pages:
                if not from_page < page_num <= to_page:
                    continue  # the fork builds units only for rendered pages (page_image_map.get(page_num) is None -> continue)
                ids.add(h(f"vision::{doc_id}::block::{chunk_id}::{block.get('id')}::{page_num}"))
    return sorted(ids)


def st(inner):  # str form of source_blocks_json: JSON text of a JSON string
    return json.dumps(inner)


P = "[1,0,0,10,10]"
cases = []


def case(name, raw_by_chunk, doc="doc1", fp=0, tp=2):
    cases.append({"name": name, "doc_id": doc, "from_page": fp, "to_page": tp, "chunks": raw_by_chunk})


def ch(cid, raw):
    return {"id": cid, "raw": raw}


case("empty_chunks_pages_only", [], tp=3)
case("range_bounds_start", [], fp=0, tp=1)
case("range_empty", [], fp=5, tp=5)
case("range_inverted", [], fp=5, tp=2)
case("range_mid", [], fp=2, tp=4)
case("no_source_blocks", [ch("c1", "null"), ch("c2", '""'), ch("c3", "[]"), ch("c4", "0"), ch("c5", "{}")])
case("non_list_truthy", [ch("c1", "5"), ch("c2", '{"a":1}'), ch("c3", "true"), ch("c4", st('{"a":[1]}')), ch("c5", st("5")), ch("c6", st("not json"))])
case("string_form_basic", [ch("c1", st(f'[{{"id":"b1","positions":[{P}]}},{{"id":"b2","positions":[[2,0,0,1,1]]}}]'))])
case("list_form_basic", [ch("c1", f'[{{"id":"b1","positions":[{P}]}}]')])
case("int_id", [ch("c1", f'[{{"id":7,"positions":[{P}]}},{{"id":-3,"positions":[{P}]}},{{"id":12345678901234567890123,"positions":[{P}]}}]')])
case("falsy_ids_fallback", [ch("c1", f'[{{"id":0,"positions":[{P}]}},{{"id":0.0,"positions":[{P}]}},{{"id":null,"positions":[{P}]}},{{"id":false,"positions":[{P}]}},{{"id":"","positions":[{P}]}},{{"id":[],"positions":[{P}]}},{{"id":{{}},"positions":[{P}]}},{{"positions":[{P}]}}]')])
case("float_ids", [ch("c1", "".join(["["] + [",".join(f'{{"id":{v},"positions":[{P}]}}' for v in ["1.0", "1.5", "1e16", "1e15", "1E22", "1e-5", "0.0001", "0.00001", "123456789012345680000", "1e400", "-1e400", "-2.50", "5e-324", "1.7976931348623157e308", "0.1", "100.0", "1e2", "NaN", "Infinity", "-Infinity", "0.30000000000000004"]), "]"]))])
case("bool_true_id", [ch("c1", f'[{{"id":true,"positions":[{P}]}}]')])
case("container_ids", [ch("c1", "[" + ",".join(f'{{"id":{v},"positions":[{P}]}}' for v in ['[1,"a",null,true,1.5]', '{"k":"it\'s","j":[1,2]}', '["a\\"b"]', '{"a":1,"b":2,"a":3}', '["\\n\\t\\u00e9\\u0001\\u200b\\ud800"]', '["x\'y\\"z"]', '[[]]', '[{}]']) + "]")])
case("idx_counts_all_elements", [ch("c1", f'[1,"x",null,[],{{"positions":[{P}]}},{{"text":"  "}},{{"text":"t"}},{{"id":"keep","text":"t"}},{{"positions":[{P}]}}]')])
case("whitespace_text_only", [ch("c1", '[{"id":"w","text":"  \\t\\n "},{"id":"w2","text":"\\u00a0\\u2003"},{"id":"w3","text":"\\u200b"},{"id":"w4","text":"\\u001c\\u001f"}]')])
case("text_nonstring", [ch("c1", '[{"id":"n1","text":5},{"id":"n2","text":[""]},{"id":"n3","text":true},{"id":"n4","text":0},{"id":"n5","text":[]},{"id":"n6","text":{"a":" "}}]')])
case("duplicate_block_ids", [ch("c1", f'[{{"id":"d","positions":[{P}]}},{{"id":"d","positions":[{P}]}},{{"id":"d","positions":[[2,0,0,1,1]]}}]'), ch("c2", f'[{{"id":"d","positions":[{P}]}}]')])
case("duplicate_chunk_ids", [ch("same", f'[{{"id":"a","positions":[{P}]}}]'), ch("same", f'[{{"id":"a","positions":[{P}]}}]')])
case("positions_shapes", [ch("c1", '[{"id":"p1","positions":"abc"},{"id":"p2","positions":{"a":1}},{"id":"p3","positions":5},{"id":"p4","positions":[[1,2,3]]},{"id":"p5","text":"t","positions":[[1,2,3,4]]},{"id":"p6","positions":[[1,2,3,4,5,6]]},{"id":"p7","positions":[["3",0,0,1,1]]},{"id":"p8","positions":[[3.9,0,0,1,1]]},{"id":"p9","positions":[[true,0,0,0,0]]},{"id":"p10","positions":[[null,0,0,1,1]]},{"id":"p11","positions":[[" 4 ",0,0,1,1]]},{"id":"p12","positions":[["1_0",0,0,1,1]]},{"id":"p13","positions":[["+5",0,0,1,1]]},{"id":"p14","positions":[["1.5",0,0,1,1]]},{"id":"p15","positions":[["\\u0663",0,0,1,1]]},{"id":"p16","positions":[[100000000000000000000,0,0,1,1]]},{"id":"p17","positions":[[-2.7,0,0,1,1]]},{"id":"p18","positions":[[1,0,0,1,"x"]]},{"id":"p19","positions":[["1__0",0,0,1,1]]},{"id":"p20","positions":[["_1",0,0,1,1]]},{"id":"p21","positions":[[1e400,0,0,1,1]]},{"id":"p22","positions":[[NaN,0,0,1,1]]},{"id":"p23","positions":[["\\u00a07\\u2003",0,0,1,1]]},{"id":"p24","positions":[[[1],0,0,1,1]]},{"id":"p25","positions":[[1.0e2,0,0,1,1]]},{"id":"p26","positions":[["0x10",0,0,1,1]]},{"id":"p27","positions":[["-0",0,0,1,1]]},{"id":"p28","positions":[[0,0,0,1,1],[0,1,1,1,1]]}]')], tp=1)
case("mixed_pages_one_block", [ch("c1", '[{"id":"m","positions":[[1,0,0,1,1],[2,0,0,1,1],[1,5,5,6,6],[3,0,0,1,1],[7,0,0,0,0]]}]')], fp=0, tp=2)
case("unicode_ids", [ch("cé中\U0001f600", '[{"id":"bé中\U0001f600","positions":[[1,0,0,1,1]]},{"id":"\\ud83d\\ude00","positions":[[1,0,0,1,1]]}]')], doc="döc中\U0001f600")
case("lone_surrogate_escape_list_form", [ch("c1", '[{"id":"a\\ud800b","positions":[[1,0,0,1,1]]},{"id":"\\udc00","positions":[[1,0,0,1,1]]},{"id":"\\ud800\\u0041","positions":[[1,0,0,1,1]]},{"id":"\\ud83d\\ud83d\\ude00","positions":[[1,0,0,1,1]]}]')])
case("lone_surrogate_in_str_form_inner_escape", [ch("c1", st('[{"id":"a\\ud800b","positions":[[1,0,0,1,1]]},{"id":"\\ude00x","positions":[[1,0,0,1,1]]}]'))])
case("lone_surrogate_in_str_form_outer_escape", [ch("c1", '"[{\\"id\\":\\"a\\ud800b\\",\\"positions\\":[[1,0,0,1,1]]}]"'), ch("c2", '"[{\\"id\\":\\"\\ud83d\\\\ude00\\",\\"positions\\":[[1,0,0,1,1]]}]"')])
case("invalid_json_str_form", [ch("c1", st('[{"id":"a"')), ch("c2", st('[{"id":"a","positions":[[1,0,0,1,1]]}] x')), ch("c3", st("[NaN]")), ch("c4", st("[{'id':1}]"))])
case("big_page_ranges", [ch("c1", '[{"id":"b","positions":[[2,0,0,1,1]]}]')], fp=1, tp=3)
case("chunk_ids_special", [ch("a::b", '[{"id":"x::y","positions":[[1,0,0,1,1]]}]'), ch("a", '[{"id":"b::x::y","positions":[[1,0,0,1,1]]}]')])
case("escaped_text_and_id", [ch("c1", '[{"id":"q\\"\\\\\\/\\b\\f\\n\\r\\t","text":"x","positions":[[1,0,0,1,1]]}]')])
case("deep_nesting_id", [ch("c1", '[{"id":' + "[" * 50 + "]" * 50 + ',"positions":[[1,0,0,1,1]]}]')])

fixture = []
for c in cases:
    chunks = [{"id": x["id"], "source_blocks_json": json.loads(x["raw"])} for x in c["chunks"]]
    ids = expected(c["doc_id"], c["from_page"], c["to_page"], chunks)
    fixture.append({
        "name": c["name"], "doc_id": c["doc_id"], "from_page": c["from_page"], "to_page": c["to_page"],
        "chunks": [{"id": x["id"], "source_blocks_raw": x["raw"]} for x in c["chunks"]],
        "unit_ids": ids,
        "storage_ids": {u: str(uuid.uuid5(uuid.NAMESPACE_URL, f"ragflow:{u}")) for u in ids},
    })

with open(out_path, "w", encoding="utf-8") as f:
    json.dump({"cases": fixture}, f, ensure_ascii=True, indent=1)
    f.write("\n")
print(len(fixture), "cases", sum(len(c["unit_ids"]) for c in fixture), "ids")
