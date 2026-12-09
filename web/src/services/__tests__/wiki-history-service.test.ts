import request from '@/utils/next-request';
import { getWikiCommit, listWikiCommits } from '../wiki-history-service';

/*
 * W3: the wiki history requests on the wire, through the app's real axios
 * instance and its interceptors; only the network adapter is stubbed. The Go
 * handler (internal/handler/file_commit.go, ListCommits) splits the page type
 * off `slug` at the first `/`.
 */

jest.mock('@/routes', () => ({ Routes: {} }));

describe('wiki history service', () => {
  let sent: any[] = [];

  beforeEach(() => {
    sent = [];
    request.defaults.adapter = async (config: any) => {
      sent.push(config);
      return {
        data: { code: 0, data: {} },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      };
    };
  });

  it.each([
    ['a bare slug', 'harbor-lights', 'topic/harbor-lights'],
    ['an already prefixed slug', 'topic/harbor-lights', 'topic/harbor-lights'],
    ['a slug with a nested /', 'people/writers', 'topic/people/writers'],
  ])(
    'lists commits with exactly one query param, slug=<page_type>/<slug>, for %s',
    async (_case, slug, wireSlug) => {
      await listWikiCommits('kb-1', 'topic', slug);

      expect(sent).toHaveLength(1);
      expect(sent[0].method).toBe('get');
      expect(sent[0].url).toBe('/api/v1/datasets/kb-1/commits');
      expect(sent[0].params).toStrictEqual({ slug: wireSlug });
      expect(sent[0].data).toBeUndefined();
      expect(request.getUri(sent[0])).toBe(
        `/api/v1/datasets/kb-1/commits?slug=${encodeURIComponent(wireSlug)}`,
      );
    },
  );

  it('gets one commit by id on the dataset commit path, with no params', async () => {
    await getWikiCommit('kb-1', 'wc-detail-0007');

    expect(sent).toHaveLength(1);
    expect(sent[0].method).toBe('get');
    expect(sent[0].url).toBe('/api/v1/datasets/kb-1/commits/wc-detail-0007');
    expect(sent[0].params).toBeUndefined();
    expect(sent[0].data).toBeUndefined();
  });
});
