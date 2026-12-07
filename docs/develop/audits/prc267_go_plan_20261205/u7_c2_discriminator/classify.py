import json,sys
old=json.load(open(sys.argv[1]))["helpers"]; new=json.load(open(sys.argv[2]))["helpers"]
def strip_new(calls):
    return [{k:v for k,v in c.items() if k not in ("parser_config","remove_keys")} if c["call"]=="reset_document_for_reparse" else c for c in calls]
def drop_old(calls):
    resets=[i for i,c in enumerate(calls) if c["call"]=="reset_document_for_reparse" and not c.get("refused")]
    if not resets: return calls
    last=resets[-1]
    return [c for i,c in enumerate(calls) if not (i>last and c["call"]=="DocumentService.update_parser_config")]
def nogpc(calls): return [c for c in calls if c["call"]!="get_parser_config"]
for h in old:
    if h not in new: continue
    nc={c["name"]:c for c in new[h]["cases"]}
    res={"N1":[], "N2":[], "residue":[]}
    for o in old[h]["cases"]:
        a=o.get("lab_output",o.get("output")); b=nc[o["name"]].get("output")
        if a==b or not isinstance(a,dict) or "calls" not in a:
            if a!=b: res["residue"].append((o["name"],"non-call output"))
            continue
        a2=dict(a,calls=drop_old(a["calls"])); b2=dict(b,calls=strip_new(b["calls"]))
        if a2==b2: res["N1"].append(o["name"]); continue
        a3=dict(a2,calls=nogpc(a2["calls"])); b3=dict(b2,calls=nogpc(b2["calls"]))
        if a3==b3: res["N2"].append(o["name"]); continue
        res["residue"].append((o["name"],[k for k in a if a.get(k)!=b.get(k)]))
    if any(res.values()):
        print("==",h); print(" N1 (carried args stripped, post-reset write dropped) equal:",len(res["N1"]))
        print(" N2 (+ get_parser_config dropped) equal:",len(res["N2"]), res["N2"])
        print(" residue:",res["residue"])
