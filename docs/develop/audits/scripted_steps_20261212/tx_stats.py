import json,sys,datetime as dt
for p in sys.argv[1:]:
    msgs=set();calls=0;u={'input_tokens':0,'cache_read_input_tokens':0,'cache_creation_input_tokens':0,'output_tokens':0};ts=[];model=set();first=None
    for line in open(p):
        try:o=json.loads(line)
        except:continue
        t=o.get('timestamp')
        if t: ts.append(t)
        if o.get('type')=='user' and first is None:
            c=o['message']['content']; first=(c if isinstance(c,str) else json.dumps(c))[:90]
        if o.get('type')!='assistant':continue
        m=o['message'];mid=m.get('id')
        model.add(m.get('model'))
        for c in m.get('content',[]):
            if c.get('type')=='tool_use':calls+=1
        if mid in msgs:continue
        msgs.add(mid)
        for k in u:u[k]+=m.get('usage',{}).get(k,0) or 0
    d=(dt.datetime.fromisoformat(ts[-1].replace('Z','+00:00'))-dt.datetime.fromisoformat(ts[0].replace('Z','+00:00'))).total_seconds()/60 if ts else 0
    print(p.split('/')[-3][:8],p.split('/')[-1][:20],model,f"msgs={len(msgs)} calls={calls} min={d:.1f}",u,'|',first)
