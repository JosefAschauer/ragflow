import re,json,sys
REG='docs/develop/production_bug_register.md'
L=open(REG).read().split('\n')
FIELD=re.compile(r'^- \*\*(Where|Bug|Evidence|Lab|Comparison|Production|Root|Fix|Pins?)\b')
top=[i for i,l in enumerate(L) if (re.match(r'^- \*\*',l) and not FIELD.match(l)) or re.match(r'^#{2,4} ',l)]
top_after_entries=[i for i in top if i>=33]
blocks=[]
for k,i in enumerate(top_after_entries):
    j=top_after_entries[k+1] if k+1<len(top_after_entries) else len(L)
    if re.match(r'^## ',L[i]) and not re.match(r'^##+ PB',L[i]): continue
    blocks.append((i,j))
recs={}
def key(i):
    m=re.match(r'^(?:- \*\*|#{2,4} )((?:RC|PB)-\d+[a-z]?)',L[i])
    return m.group(1) if m else None
cand=0
for (i,j) in blocks:
    k=key(i)
    if k is None:
        cand+=1; k='CAND-%d'%cand
    rec=recs.setdefault(k,dict(id=k,spans=[],parent=None))
    rec['spans'].append([i+1,j])
for (i,j) in blocks:
    pk=key(i) or [r for r in recs.values() if [i+1,j] in r['spans']][0]['id']
    # nested definitions
    nested=[x for x in range(i+1,j) if re.match(r'^(\s+)- \*\*RC-(\d+[a-z]?)',L[x])]
    for x in nested:
        ind=len(re.match(r'^(\s+)',L[x]).group(1))
        nid='RC-'+re.match(r'^\s+- \*\*RC-(\d+[a-z]?)',L[x]).group(1)
        if nid==pk: continue
        y=x+1
        while y<j and not (re.match(r'^(\s*)- ',L[y]) and len(re.match(r'^(\s*)',L[y]).group(1))<=ind): y+=1
        if nid in recs and recs[nid]['parent'] is None and recs[nid]['spans'] and not any(s[0]>i and s[1]<=j for s in recs[nid]['spans']):
            # already top-level defined: record mention span as extra only if it's a note
            recs[nid].setdefault('notes',[]).append([x+1,y]); continue
        r=recs.setdefault(nid,dict(id=nid,spans=[],parent=pk))
        r['spans'].append([x+1,y]); r['parent']=pk
        first_nested=nested[0]
        r['parent_head']=[i+1,first_nested]
# assert
ids=set(recs)
for n in range(1,378):
    if 'RC-%d'%n not in ids: print('MISSING RC-%d'%n)
for n in range(1,6):
    if 'PB-%d'%n not in ids: print('MISSING PB-%d'%n)
for r in recs.values():
    r['chars']=sum(len('\n'.join(L[a-1:b])) for a,b in r['spans'])
json.dump(list(recs.values()),open(sys.argv[1],'w'),indent=0)
print(len(recs),'records', sum(r['chars'] for r in recs.values()),'chars')
print('multi-span:',[ (r['id'],r['spans']) for r in recs.values() if len(r['spans'])>1])
print('nested:',len([r for r in recs.values() if r['parent']]))
print('extra ids:',sorted(i for i in ids if not re.match(r'^(RC-\d+|PB-\d|CAND)',i) or re.match(r'RC-\d+[a-z]',i)))
