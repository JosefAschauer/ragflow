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
const { RehypeSanitizeAssistantMarkdown } = await loadTs('constants/markdown-rehype-plugins.ts');
const { MarkdownRemarkPlugins } = await loadTs('constants/markdown-remark-plugins.ts');
console.log('remark plugins:', MarkdownRemarkPlugins.map(p => (Array.isArray(p)?p[0]:p).name));
const render = (s) => renderToStaticMarkup(React.createElement(Markdown, { remarkPlugins: MarkdownRemarkPlugins, rehypePlugins: [rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeKatex] }, s));
const cases = JSON.parse(readFileSync(0,'utf8'));
for (const [name, s] of cases) {
  const h = render(s);
  const disp = (h.match(/katex-display/g)||[]).length, inl = (h.match(/class="katex"/g)||[]).length, err=(h.match(/katex-error/g)||[]).length;
  const skel = h.replace(/<span class="katex[\s\S]*?<\/annotation><\/semantics><\/math><\/span>[\s\S]*?(?=<\/span><\/span>|<\/span>)/g,'[K]').replace(/<span class="katex-html"[\s\S]*?<\/span><\/span><\/span>/g,'');
  console.log(`${name}\tdisplay=${disp}\tkatex=${inl}\terr=${err}\n   ${h.replace(/<math[\s\S]*?<\/math>/g,'M').replace(/<span class="katex-html"[\s\S]*?(?=<\/span><\/span>(<\/span>)?(<\/p>|<\/td>|<\/li>|$| ))/g,'').slice(0,300)}`);
}
