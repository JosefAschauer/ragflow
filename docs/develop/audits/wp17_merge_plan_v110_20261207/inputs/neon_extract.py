import json, sys
path = sys.argv[1]
lines = [l for l in open(path) if l.strip()]
tools = denied = 0
last = None
for l in lines:
    try:
        o = json.loads(l)
    except Exception:
        continue
    last = o
    s = json.dumps(o)
    if '"tool_use"' in s or '"tool_call"' in s:
        tools += 1
    if 'denied' in s:
        denied += 1
print(f"events={len(lines)} tool_events~{tools} denied_mentions={denied}")
res = (last or {}).get("result", {})
resp = res.get("response") if isinstance(res, dict) else None
print(resp if resp else json.dumps(last)[:3000])
