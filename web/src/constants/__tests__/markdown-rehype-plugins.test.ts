import type { Element } from 'hast';
import { assistantUrlTransform } from '../markdown-rehype-plugins';

// The ESM-only packages are mocked; the real default is exercised by
// audits/web_upstream_small_20261119/data_img_replay.mjs. This stand-in
// empties data: URLs as react-markdown's defaultUrlTransform does.
jest.mock('react-markdown', () => ({
  defaultUrlTransform: (url: string) => (/^data:/i.test(url) ? '' : url),
}));
jest.mock('hast-util-sanitize', () => ({ defaultSchema: {} }));
jest.mock('rehype-sanitize', () => jest.fn());

const node = (tagName: string) =>
  ({ type: 'element', tagName, properties: {}, children: [] }) as Element;
const PNG = 'data:image/png;base64,iVBORw0KGgo=';

describe('assistantUrlTransform (RC-208)', () => {
  it.each([
    ['img src data:image png base64', PNG, 'src', 'img', PNG],
    [
      'img src data:image svg base64',
      'data:image/svg+xml;base64,PHN2Zz4=',
      'src',
      'img',
      'data:image/svg+xml;base64,PHN2Zz4=',
    ],
    ['img src data:image not base64', 'data:image/png,xyz', 'src', 'img', ''],
    [
      'img src unlisted image type',
      'data:image/bmp;base64,Qk0=',
      'src',
      'img',
      '',
    ],
    ['img src data:text/html', 'data:text/html,<b>x</b>', 'src', 'img', ''],
    ['img other url attribute', PNG, 'longDesc', 'img', ''],
    ['a href data:image', PNG, 'href', 'a', ''],
    ['non-img src data:image', PNG, 'src', 'video', ''],
    ['img src https', 'https://x/y.png', 'src', 'img', 'https://x/y.png'],
  ])('%s', (_shape, url, key, tag, expected) => {
    expect(assistantUrlTransform(url, key, node(tag))).toBe(expected);
  });
});
