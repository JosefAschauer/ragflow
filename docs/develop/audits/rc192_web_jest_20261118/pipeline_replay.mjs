// RC-192 unit C check: replays HighLightMarkdown's real lab pipeline WITHOUT the DOMPurify string pass:
// preprocessLaTeX (unit B form) -> react-markdown [remark-gfm, remark-breaks, remark-math]
// -> rehype [raw, sanitize(MarkdownSanitizeSchema as in src/constants/markdown-rehype-plugins.ts), katex].
// Usage: node pipeline_replay.mjs <web/node_modules dir>
import { createRequire } from 'node:module';
const require = createRequire(process.argv[2].replace(/\/?$/, '/'));
const imp = async (m) => import(require.resolve(m));
const React = (await imp('react')).default;
const { renderToStaticMarkup } = await imp('react-dom/server');
const Markdown = (await imp('react-markdown')).default;
const rehypeRaw = (await imp('rehype-raw')).default;
const rehypeSanitize = (await imp('rehype-sanitize')).default;
const { defaultSchema } = await imp('hast-util-sanitize');
const rehypeKatex = (await imp('rehype-katex')).default;
const remarkGfm = (await imp('remark-gfm')).default;
const remarkBreaks = (await imp('remark-breaks')).default;
const remarkMath = (await imp('remark-math')).default;

const schema = {
  ...defaultSchema,
  tagNames: [...defaultSchema.tagNames, 'think', 'retrieving', 'section', 'details', 'summary'],
  attributes: { ...defaultSchema.attributes, '*': [...defaultSchema.attributes['*'], 'className'] },
  protocols: { ...defaultSchema.protocols, src: [...defaultSchema.protocols.src, 'data'] },
};
const BLOCK = /\\\[([\s\S]*?)\\\]/g;
const INLINE = /\\\(([\s\S]*?)\\\)/g;
const norm = (e) => (e.includes('\\') ? e : e.trim());
const pre = (c) =>
  c
    .replace(/\\{2,}([[\]()])/g, '\\$1')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&')
    .replace(BLOCK, (_, e) => `$$${norm(e)}$$`)
    .replace(INLINE, (_, e) => `$${norm(e)}$`);

const cases = {
  xss_raw: 'hello <img src=x onerror="alert(1)" /><script>alert(1)</script><b>safe</b>',
  xss_entities: '&lt;img src=x onerror="alert(1)" /&gt;&lt;script&gt;alert(1)&lt;/script&gt;safe',
  xss_iframe_svg_link:
    '<iframe src="javascript:alert(1)"></iframe><svg onload="alert(1)"></svg><a href="javascript:alert(1)">x</a>',
  embed_fence: '```html\n<iframe src="https://x/y" style="width:100%"></iframe>\n```',
  inline_code: 'Code: `a < b && <T>(y)`',
};
let survivors = 0;
for (const [name, input] of Object.entries(cases)) {
  const html = renderToStaticMarkup(
    React.createElement(
      Markdown,
      {
        remarkPlugins: [remarkGfm, remarkBreaks, remarkMath],
        rehypePlugins: [rehypeRaw, [rehypeSanitize, schema], rehypeKatex],
      },
      pre(input),
    ),
  );
  // Live markup = a real element/attribute, not escaped text inside <code>.
  const live = /<script|<iframe|<svg|\son\w+=|href="javascript:/i.test(html);
  if (name.startsWith('xss') && live) survivors++;
  console.log(`${name}\tlive_markup=${live}\t${html}`);
}
console.log(`XSS_SURVIVORS=${survivors}`);
