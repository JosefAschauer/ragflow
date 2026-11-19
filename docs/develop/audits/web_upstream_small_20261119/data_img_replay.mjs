// RC-208: renders inline-image shapes through the real assistant pipeline
//   react-markdown (MarkdownRemarkPlugins) -> rehype [rehype-raw, RehypeSanitizeAssistantMarkdown] -> static HTML,
// once with react-markdown's default urlTransform (before) and once with the lab's assistantUrlTransform (after).
// The allow-list and the transform are loaded from the lab's TypeScript sources. The `img` component override
// (SafeImg) is not part of this replay; it renders a real <img> for a data:image src.
// Usage: node data_img_replay.mjs <repo root> <web/node_modules dir>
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
  code = code.replace(/from\s+['"]([^'"]+)['"]/g, (whole, spec) => {
    if (spec.startsWith('.') || spec.startsWith('@/')) throw new Error(`unmapped import ${spec} in ${rel}`);
    return `from '${pathToFileURL(require.resolve(spec)).href}'`;
  });
  return import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);
};

const React = (await imp('react')).default;
const { renderToStaticMarkup } = await imp('react-dom/server');
const Markdown = (await imp('react-markdown')).default;
const rehypeRaw = (await imp('rehype-raw')).default;
const { RehypeSanitizeAssistantMarkdown, assistantUrlTransform } = await loadTs('constants/markdown-rehype-plugins.ts');
const { MarkdownRemarkPlugins } = await loadTs('constants/markdown-remark-plugins.ts');

const PNG = 'data:image/png;base64,iVBORw0KGgo=';
// [name, input, want the data:image src kept (after), forbidden substring in the after output]
const cases = [
  ['md image', `![chart](${PNG})`, true, null],
  ['raw img', `<img src="${PNG}" alt="c">`, true, null],
  ['raw img data:text/html', '<img src="data:text/html,<script>alert(1)</script>">', false, 'data:text'],
  ['link to data:image', `[x](${PNG})`, false, 'href="data:'],
  ['raw a href data:image', `<a href="${PNG}">x</a>`, false, 'href="data:'],
  ['img javascript:', '<img src="javascript:alert(1)">', false, 'javascript:'],
];
const render = (input, urlTransform) =>
  renderToStaticMarkup(
    React.createElement(
      Markdown,
      { remarkPlugins: MarkdownRemarkPlugins, rehypePlugins: [rehypeRaw, RehypeSanitizeAssistantMarkdown], urlTransform },
      input,
    ),
  );
let bad = 0;
for (const [name, input, keep, forbidden] of cases) {
  const before = render(input, undefined);
  const after = render(input, assistantUrlTransform);
  const kept = after.includes(`src="${PNG}"`);
  const ok = kept === keep && (forbidden === null || !after.includes(forbidden));
  if (!ok) bad++;
  console.log(`${ok ? 'OK ' : 'BAD'}\t${name}\tbefore_kept=${before.includes(`src="${PNG}"`)}\tafter_kept=${kept}\t${after}`);
}
console.log(`BAD=${bad}/${cases.length}`);
process.exitCode = bad ? 1 : 0;
