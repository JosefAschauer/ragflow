import { readFileSync } from 'fs';
import path from 'path';

// routes.tsx cannot load under Jest (createBrowserRouter at module scope), so
// the corpus gaps route is pinned on its source: an upstream merge of the
// route table that drops it fails here (go_lab_rebase_prompt.md L78).
const routes = readFileSync(
  path.resolve(__dirname, '../../../../routes.tsx'),
  'utf8',
);
const mock = jest.requireActual('../../../../../__mocks__/routes.js').Routes;

it('declares Routes.CorpusGaps as the mock does', () => {
  expect(routes).toContain("  CorpusGaps = '/corpus-gaps',\n");
  expect(mock.CorpusGaps).toBe('/corpus-gaps');
});

it('registers the dataset child route to the corpus gaps page', () => {
  expect(routes).toContain(
    '            path: `${Routes.DatasetBase}${Routes.CorpusGaps}/:id`,\n' +
      "            Component: () => import('@/pages/dataset/corpus-gaps'),\n",
  );
});
