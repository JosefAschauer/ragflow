import fs from 'fs'; import path from 'path';
const en = (await import(process.argv[2])).default.translation;
const resolves = k => k.split('.').reduce((n,p)=> n && typeof n==='object'? n[p]:undefined, en) !== undefined;
const KEY = `'([A-Za-z0-9_.]+)'`;
function unresolved(source){
  const starts=[0,...[...source.matchAll(/^(?:export )?(?:function |const [A-Za-z0-9_]+ = )/gm)].map(m=>m.index)]; starts.push(source.length);
  const filePrefix = source.match(new RegExp(`useTranslate\\(\\s*${KEY}`))?.[1]; const wanted=[];
  for(let i=0;i<starts.length-1;i++){ const body=source.slice(starts[i],starts[i+1]);
    const prefix=body.match(new RegExp(`useTranslate\\(\\s*${KEY}`))?.[1];
    for(const m of body.matchAll(new RegExp(`\\bt\\(\\s*${KEY}(\\s*,\\s*['"\`])?`,'g'))){ if(m[2]) continue; wanted.push(prefix?`${prefix}.${m[1]}`:m[1]); }
    for(const m of body.matchAll(new RegExp(`\\btCommon\\(\\s*${KEY}`,'g'))) wanted.push(`common.${m[1]}`);
    for(const m of body.matchAll(new RegExp(`labelKey: ${KEY}`,'g'))) wanted.push(filePrefix?`${filePrefix}.${m[1]}`:m[1]);
  } return wanted.filter(k=>!resolves(k)); }
function walk(d){ return fs.readdirSync(d,{withFileTypes:true}).flatMap(e=> e.isDirectory()? (e.name==='__tests__'?[]:walk(path.join(d,e.name))) : (/\.tsx?$/.test(e.name)&&!/\.test\./.test(e.name)? [path.join(d,e.name)]:[])); }
for (const root of process.argv.slice(3)) for (const f of walk(root)) { const u=unresolved(fs.readFileSync(f,'utf8')); if(u.length) console.log(f.replace(/.*web\/src\//,''), u); }
