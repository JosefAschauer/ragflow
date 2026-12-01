import json,subprocess,hashlib,sys,os
P='/home/jo/rf/ragflow_p1'
m=json.load(open('vision_sidecar/manifest.json'));F=m['files']
def blob(c,p):
    r=subprocess.run(['git','-C',P,'show',f'{c}:{p}'],capture_output=True)
    return r.stdout if r.returncode==0 else None
def h(b): return hashlib.sha256(b).hexdigest()[:12] if b is not None else '-'
def nh(rev,p):
    r=subprocess.run(['git','-C',P,'diff','--numstat',rev,p],capture_output=True,text=True);return r.stdout.strip()
for line in open(sys.argv[1]):
    st,p=line.split('\t',1);p=p.strip()
    e=F.get(p)
    parent=blob('5d94e1a25',p); merged=blob('781ac44d0',p)
    vpath='vision_sidecar/vendor/'+p
    vb=open(vpath,'rb').read() if os.path.exists(vpath) else None
    if e is None:
        cls='NOT-VENDORED'
    else:
        base=blob(e['commit'],p)
        lc='lab_change' in e
        if vb==parent: cls='VENDORED=parent (applies clean)'
        elif vb==merged: cls='VENDORED=merged'
        elif not lc and vb==base: cls='VENDORED=older base %s (base->parent drift)'%e['commit'][:9]
        elif lc: cls='VENDORED lab_change (base %s)'%e['commit'][:9]
        else: cls='VENDORED differs, no lab_change?!'
        # base->parent drift lines
        d=subprocess.run(['git','-C',P,'diff','--numstat',e['commit'],'5d94e1a25','--',p],capture_output=True,text=True).stdout.split()
        cls+=' | base..parent +%s-%s'%(d[0],d[1]) if d else ' | base..parent 0'
    s=subprocess.run(['git','-C',P,'diff','--numstat','781ac44d0^1','781ac44d0','--',p],capture_output=True,text=True).stdout.split()
    print(f"{st}\t{p}\tstep4 +{s[0] if s else '?'}-{s[1] if s else '?'}\t{cls}")
