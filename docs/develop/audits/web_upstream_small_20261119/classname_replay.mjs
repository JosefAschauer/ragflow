// RC-207: renders assistant markdown shapes through the real pipeline
//   preprocessLaTeX-free input -> react-markdown (MarkdownRemarkPlugins) -> rehype [rehype-raw, sanitize, rehype-katex]
// with the old allow-list (className on every tag) and the lab's new one (MarkdownSanitizeSchema from source).
// Legitimate shapes must render byte-identically; attacker classes must be gone in the new output.
// Usage: node classname_replay.mjs <repo root> <web/node_modules dir>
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
const rehypeKatex = (await imp('rehype-katex')).default;
const rehypeSanitize = (await imp('rehype-sanitize')).default;
const { MarkdownSanitizeSchema } = await loadTs('constants/markdown-rehype-plugins.ts');
const { MarkdownRemarkPlugins } = await loadTs('constants/markdown-remark-plugins.ts');
const { defaultSchema } = await imp('hast-util-sanitize');

const oldSchema = {
  ...MarkdownSanitizeSchema,
  attributes: { ...defaultSchema.attributes, '*': [...(defaultSchema.attributes['*'] ?? []), 'className'] },
};
const render = (input, schema) =>
  renderToStaticMarkup(
    React.createElement(
      Markdown,
      { remarkPlugins: MarkdownRemarkPlugins, rehypePlugins: [rehypeRaw, [rehypeSanitize, schema], rehypeKatex] },
      input,
    ),
  );

const legit = {
  code_fence: '```ts\nconst a: Array<number> = [];\n```',
  mermaid_fence: '```mermaid\ngraph TD; A-->B\n```',
  inline_math: 'Energy $E = mc^2$ holds.',
  display_math: 'Before\n\n$$\n\\frac{a}{b}\n$$\n\nAfter',
  think: '<details class="think"><summary>Thinking...</summary>reasoning</details>\n\nAnswer.',
  retrieving: '<details class="retrieving"><summary>Retrieving...</summary>x</details>',
  task_list: '- [x] done\n- [ ] todo',
  footnote: 'Text[^1]\n\n[^1]: Note.',
  table: '| a | b |\n|---|---|\n| 1 | 2 |',
};
const attacks = {
  overlay_div: '<div class="fixed inset-0 z-50 bg-white">covered</div>',
  span_class: '<span class="hidden">x</span>',
  details_other_class: '<details class="fixed inset-0"><summary>s</summary>t</details>',
  code_other_class: '<code class="fixed inset-0">c</code>',
};

let bad = 0;
for (const [name, input] of Object.entries(legit)) {
  const a = render(input, oldSchema);
  const b = render(input, MarkdownSanitizeSchema);
  const same = a === b;
  const katexOk = !/katex-error/.test(b);
  if (!same || !katexOk) bad++;
  console.log(`${same && katexOk ? 'OK ' : 'BAD'}\tlegit_${name}\tidentical=${same}\tkatex_errors=${!katexOk}`);
}
for (const [name, input] of Object.entries(attacks)) {
  const a = render(input, oldSchema);
  const b = render(input, MarkdownSanitizeSchema);
  const gone = !/fixed|inset-0|class="hidden"/.test(b);
  if (!gone) bad++;
  console.log(`${gone ? 'OK ' : 'BAD'}\tattack_${name}\tbefore=${a}\tafter=${b}`);
}
console.log(`BAD=${bad}`);
process.exitCode = bad ? 1 : 0;
