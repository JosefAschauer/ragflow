import api from '@/utils/api';
import request from '@/utils/next-request';
import { createDatasetOfKind } from '../fork-dataset-service';

/*
 * The create request on the wire, through the app's real axios instance and
 * its interceptors; only the network adapter is stubbed.
 */

jest.mock('@/routes', () => ({ Routes: {} }));

describe('createDatasetOfKind', () => {
  let sent: any[] = [];

  beforeEach(() => {
    sent = [];
    request.defaults.adapter = async (config: any) => {
      sent.push(config);
      return {
        data: { code: 0, data: { id: 'kb-new' } },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      };
    };
  });

  it.each(['upstream', 'fork'] as const)(
    'posts to the datasets URL with ?dataset_kind=%s and the body as it is',
    async (kind) => {
      const body = { name: 'A', embedding_model: 'e', chunk_method: 'book' };
      const { data } = await createDatasetOfKind(body, kind);

      expect(data.code).toBe(0);
      expect(sent).toHaveLength(1);
      expect(sent[0].method).toBe('post');
      expect(request.getUri(sent[0])).toBe(
        `${api.createKb}?dataset_kind=${kind}`,
      );
      const wireBody =
        typeof sent[0].data === 'string'
          ? JSON.parse(sent[0].data)
          : sent[0].data;
      expect(wireBody).toStrictEqual(body);
    },
  );
});
