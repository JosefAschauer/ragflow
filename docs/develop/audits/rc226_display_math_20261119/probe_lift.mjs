import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
const [repo, nodeModules] = process.argv.slice(2);
const require = createRequire(nodeModules.replace(/\/?$/, '/'));
const imp = async (m) => import(pathToFileURL(require.resolve(m)).href);
const { transformSync } = require('esbuild');
const loadTs = async (rel) => {
  const src = readFileSync(`${repo}/web/src/${rel}`, 'utf8');
  let { code } = transformSync(src, { loader: 'ts', format: 'esm' });
  code = code.replace(/from\s+['"]([^'"]+)['"]/g, (w, spec) => `from '${pathToFileURL(require.resolve(spec)).href}'`);
  return import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);
};
const React = (await imp('react')).default;
const { renderToStaticMarkup } = await imp('react-dom/server');
const Markdown = (await imp('react-markdown')).default;
const rehypeRaw = (await imp('rehype-raw')).default;
const rehypeKatex = (await imp('rehype-katex')).default;
const remarkGfm = (await imp('remark-gfm')).default;
const remarkMath = (await imp('remark-math')).default;
const remarkBreaks = (await imp('remark-breaks')).default;
const { RehypeSanitizeAssistantMarkdown } = await loadTs('constants/markdown-rehype-plugins.ts');
const { preprocessLaTeX } = await (async () => { const chat = readFileSync(`${repo}/web/src/utils/chat.ts`,'utf8'); const s=chat.indexOf('const BLOCK_MATH_RE'); const e=chat.indexOf('\n};', chat.indexOf('export const preprocessLaTeX'))+3; return import(`data:text/javascript;base64,${Buffer.from(transformSync(chat.slice(s,e),{loader:'ts',format:'esm'}).code).toString('base64')}`)})();

let seen = [];
const isBlank = (n) => (n.type === 'text' && !n.value.trim()) || n.type === 'break';
function trimEdges(kids) {
  while (kids.length && isBlank(kids[0])) kids.shift();
  while (kids.length && isBlank(kids[kids.length-1])) kids.pop();
  if (kids.length && kids[0].type==='text') kids[0] = {...kids[0], value: kids[0].value.replace(/^\s+/,'')};
  if (kids.length && kids.at(-1).type==='text') kids[kids.length-1] = {...kids.at(-1), value: kids.at(-1).value.replace(/\s+$/,'')};
  return kids;
}
const remarkDisplayMath = () => (tree, file) => {
  const source = String(file.value ?? '');
  const isDisplay = (n) => n.type === 'inlineMath' && n.position && source.startsWith('$$', n.position.start.offset);
  const visit = (parent) => {
    if (!parent.children) return;
    const out = [];
    for (const child of parent.children) {
      if (child.type === 'paragraph' && child.children.some(isDisplay)) {
        let run = [];
        const flush = () => { const k = trimEdges(run); if (k.length) out.push({ type: 'paragraph', children: k }); run = []; };
        for (const c of child.children) {
          if (isDisplay(c)) { flush(); out.push({ type: 'math', meta: null, value: c.value, data: { hName: 'pre', hChildren: [{ type: 'element', tagName: 'code', properties: { className: ['language-math', 'math-display'] }, children: [{ type: 'text', value: c.value }] }] } }); }
          else run.push(c);
        }
        flush();
      } else { visit(child); out.push(child); }
    }
    parent.children = out;
  };
  seen.push(source.length > 0);
  visit(tree);
};
const render = (s, lift) => renderToStaticMarkup(React.createElement(Markdown, { remarkPlugins: lift ? [remarkGfm, remarkMath, remarkDisplayMath, remarkBreaks] : [remarkGfm, remarkMath, remarkBreaks], rehypePlugins: [rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeKatex] }, preprocessLaTeX(s)));
const strip = (h) => h.replace(/<span class="katex-display">[\s\S]*?<\/math><\/span>/g, '[D]').replace(/<span class="katex"><span class="katex-mathml"><math[\s\S]*?<\/math><\/span>/g,'[I]').replace(/<span class="katex-html"[\s\S]*?<\/span><\/span><\/span>(<\/span>)?/g,'').replace(/\n/g,'⏎');
const cases = JSON.parse(readFileSync(process.argv[4],'utf8'));
for (const [name, s] of cases) {
  const b = render(s,false), a = render(s,true);
  const c = (h)=>`disp=${(h.match(/katex-display/g)||[]).length} kat=${(h.match(/class="katex"/g)||[]).length} err=${(h.match(/katex-error/g)||[]).length}`;
  console.log(`== ${name}\n  before ${c(b)}\n  after  ${c(a)}  ${strip(a).slice(0,400)}`);
}
console.log('file.value available:', seen.every(Boolean), seen.length);
