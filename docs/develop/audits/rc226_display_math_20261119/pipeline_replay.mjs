// RC-192 unit C / rebase prompt L68: executes HighLightMarkdown's real sanitizing pipeline (no DOMPurify string
// pass) on XSS payloads and code text:
//   preprocessLaTeX (the lab's src/utils/chat.ts) -> react-markdown with MarkdownRemarkPlugins
//   -> rehype [rehype-raw, RehypeSanitizeAssistantMarkdown, rehype-katex] -> static HTML.
// The plugin lists, the allow-list and preprocessLaTeX are loaded from the lab's own TypeScript sources (esbuild
// transform), so a change to MarkdownSanitizeSchema is exercised, not a copy of it.
// Not covered: the component's `components` map (SafeImg, SyntaxHighlighter), which renders after sanitizing.
// Usage: node pipeline_replay.mjs <repo root> <web/node_modules dir>
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const [repo, nodeModules] = process.argv.slice(2);
const require = createRequire(nodeModules.replace(/\/?$/, '/'));
const imp = async (m) => import(pathToFileURL(require.resolve(m)).href);
const { transformSync } = require('esbuild');

// Load one lab TS module as ESM: bare imports resolve from nodeModules; relative and `@/` imports are refused.
const loadTs = async (rel) => {
  const src = readFileSync(`${repo}/web/src/${rel}`, 'utf8');
  let { code } = transformSync(src, { loader: 'ts', format: 'esm' });
  code = code.replace(/from\s+['"]([^'"]+)['"]/g, (whole, spec) => {
    // RC-226: a relative import of a sibling .ts module is loaded the same way.
    // The sibling must have no imports of its own (remark-display-math.ts has none).
    if (spec.startsWith('./')) {
      const sib = readFileSync(`${repo}/web/src/${rel.replace(/[^/]*$/, '')}${spec.slice(2)}.ts`, 'utf8');
      const js = transformSync(sib, { loader: 'ts', format: 'esm' }).code;
      if (/\bfrom\s+['"]/.test(js)) throw new Error(`sibling ${spec} has imports`);
      return `from 'data:text/javascript;base64,${Buffer.from(js).toString('base64')}'`;
    }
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
const { RehypeSanitizeAssistantMarkdown } = await loadTs('constants/markdown-rehype-plugins.ts');
const { MarkdownRemarkPlugins } = await loadTs('constants/markdown-remark-plugins.ts');

// preprocessLaTeX from the lab's chat.ts: extract the function and its regex/helper constants only.
const chat = readFileSync(`${repo}/web/src/utils/chat.ts`, 'utf8');
const pick = (re) => {
  const m = chat.match(re);
  if (!m) throw new Error(`chat.ts: ${re} not found`);
  return m[0];
};
const latexSrc = [
  pick(/const BLOCK_MATH_RE = [^\n]+/),
  pick(/const INLINE_MATH_RE = [^\n]+/),
  pick(/const BACKSLASH_RUN_RE = [^\n]+/),
  pick(/const unescapeEquation = [\s\S]*?\n};/),
  pick(/const normalizeEquation = [\s\S]*?;\n/),
  pick(/export const preprocessLaTeX = [\s\S]*?\n};/),
].join('\n');
const latexJs = transformSync(latexSrc, { loader: 'ts', format: 'esm' }).code;
const { preprocessLaTeX } = await import(`data:text/javascript;base64,${Buffer.from(latexJs).toString('base64')}`);

const xss = {
  raw: 'hello <img src=x onerror="alert(1)" /><script>alert(1)</script><b>safe</b>',
  entities: '&lt;img src=x onerror="alert(1)" /&gt;&lt;script&gt;alert(1)&lt;/script&gt;safe',
  iframe_svg_link:
    '<iframe src="javascript:alert(1)"></iframe><svg onload="alert(1)"></svg><a href="javascript:alert(1)">x</a>',
  encoded_js_href: '<a href="jav&#x61;script:alert(1)">a</a><a href=" javascript:alert(1)">b</a>',
  data_href: '<a href="data:text/html,<script>alert(1)</script>">d</a>',
  md_js_link: '[x](javascript:alert(1)) ![y](javascript:alert(1))',
  wrapper_handlers:
    '<details ontoggle="alert(1)" open><summary onclick="alert(1)">s</summary></details><think onmouseover="alert(1)">t</think><section style="x">u</section>',
  embed_tags:
    '<style>*{}</style><link rel=stylesheet href=//e><object data=//e></object><embed src=//e><base href=//e><form action=//e><input></form>',
  mxss: '<math><mtext><table><mglyph><style><img src=x onerror=alert(1)></style></mglyph></table></mtext></math>',
  katex_href: '$\\href{javascript:alert(1)}{x}$ $$\\url{javascript:alert(1)}$$',
};
// Live = an executable or embedding element, or, inside a real tag (not escaped text), an on* handler attribute or
// a script-capable URL.
const LIVE =
  /<(script|iframe|svg|object|embed|base|link|style|form)\b|<[a-z][^>]*\son[a-z]+=|<[a-z][^>]*(href|src|action)="\s*(javascript|data:text\/html)/i;
const codeCases = {
  embed_fence: ['```html\n<iframe src="https://x/y" style="width:100%"></iframe>\n```', '&lt;iframe src=&quot;https://x/y&quot;'],
  inline_code: ['Code: `a < b && <T>(y)`', '&lt;T&gt;(y)'],
};
const render = (input) =>
  renderToStaticMarkup(
    React.createElement(
      Markdown,
      {
        remarkPlugins: MarkdownRemarkPlugins,
        rehypePlugins: [rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeKatex],
      },
      preprocessLaTeX(input),
    ),
  );
// KaTeX's own MathML output is generated markup, not input; drop it before the live check.
const withoutKatexMathml = (html) => html.replace(/<math xmlns="http:\/\/www\.w3\.org\/1998\/Math\/MathML"[\s\S]*?<\/math>/g, '');

let survivors = 0;
for (const [name, input] of Object.entries(xss)) {
  const html = render(input);
  const live = LIVE.test(withoutKatexMathml(html));
  if (live) survivors++;
  console.log(`xss_${name}\tlive=${live}\t${html}`);
}
let codeLost = 0;
for (const [name, [input, expected]] of Object.entries(codeCases)) {
  const html = render(input);
  const kept = html.includes(expected);
  if (!kept) codeLost++;
  console.log(`code_${name}\tkept=${kept}\t${html}`);
}
console.log(`XSS_SURVIVORS=${survivors} CODE_TEXT_LOST=${codeLost}`);
process.exitCode = survivors || codeLost ? 1 : 0;
