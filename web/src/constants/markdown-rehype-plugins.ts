import { defaultSchema } from 'hast-util-sanitize';
import { defaultUrlTransform, type UrlTransform } from 'react-markdown';
import rehypeSanitize from 'rehype-sanitize';
import type { PluggableList } from 'unified';

/**
 * Allow-list for assistant-rendered markdown.
 *
 * The renderers run `rehype-raw`, so raw HTML inside a message becomes real
 * nodes. Sanitizing the markdown *string* before that cannot hold:
 * `preprocessLaTeX()` decodes `&lt;`/`&gt;`/`&amp;` back into markup afterwards,
 * so an entity-encoded payload is inert while the allow-list inspects it and
 * live again by the time rehype-raw parses it. Sanitizing the tree closes that
 * gap, and it leaves text nodes alone -- which a string-level pass cannot do,
 * because escaping `<` breaks `$a < b$` for KaTeX and drops `Array<number>`
 * inside code fences.
 */
export const MarkdownSanitizeSchema = {
  ...defaultSchema,
  tagNames: [
    ...(defaultSchema.tagNames ?? []),
    // wrappers injected by replaceThinkToSection / replaceRetrievingToSection
    'think',
    'retrieving',
    'section',
    'details',
    'summary',
  ],
  // Only the classes the pipeline itself emits: a class on any tag would let
  // model or prompt text restyle the page (a full-screen overlay). The
  // default already keeps `language-*` on code, which fences and rehype-katex
  // (`language-math`) need.
  attributes: {
    ...defaultSchema.attributes,
    // replaceThinkToSection / replaceRetrievingToSection wrappers.
    details: [['className', 'think', 'retrieving']],
    // No `srcSet` (the default's only `source` attribute): no protocol rule
    // reaches it and react-markdown's `urlTransform` does not see it, so a
    // `data:` or `javascript:` candidate would survive. `<picture>` falls back
    // to its `<img>`, whose `src` both checks cover.
    source: [],
  },
  protocols: {
    ...defaultSchema.protocols,
    // Assistant answers legitimately embed inline images as `data:` URLs
    // (base64 charts, screenshots). `img` is the only src-bearing tag left in
    // the allow-list -- script/iframe/object/embed are not in `tagNames` -- and
    // a `data:` payload loaded through <img> cannot execute script, so this
    // re-enables inline images without re-opening a script sink.
    src: [...(defaultSchema.protocols?.src ?? []), 'data'],
  },
};

// Base64 raster images and SVG, as #15212 first allowed for agent messages.
const DATA_IMAGE_URL = /^data:image\/(png|jpe?g|gif|webp|svg\+xml);base64,/;

/**
 * react-markdown's `urlTransform` for every assistant markdown renderer. Its
 * default empties every `data:` URL after the rehype plugins ran, which would
 * undo the allow-list's `data` exception above; this keeps base64 image data
 * on `img src` only and leaves every other URL to the default.
 */
export const assistantUrlTransform: UrlTransform = (url, key, node) =>
  key === 'src' && node.tagName === 'img' && DATA_IMAGE_URL.test(url)
    ? url
    : defaultUrlTransform(url);

/**
 * Apply the allow-list to the parsed tree. Keep this after `rehype-raw` and
 * before `rehype-katex`: KaTeX emits markup the allow-list does not cover.
 */
export const RehypeSanitizeAssistantMarkdown: PluggableList[number] = [
  rehypeSanitize,
  MarkdownSanitizeSchema,
];
