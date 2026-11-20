import request from '@/utils/request';
import { getCorpusCoverage, startCorpusCoverage } from '../knowledge-service';

/*
 * The corpus coverage requests as Go R2/R3 read them
 * (internal/handler/fork_eval.go StartCoverage, GetCoverage): the start body
 * carries symbol_map only when a map is picked, the read sends it as a query
 * parameter only then (TestStartCoverage posts `{}` and `{"symbol_map": …}`).
 */

jest.mock('@/utils/request', () => ({
  __esModule: true,
  default: { get: jest.fn(), post: jest.fn() },
}));

const url = '/api/v1/datasets/kb-1/coverage';

beforeEach(() => jest.clearAllMocks());

it('starts with an empty body for Auto', async () => {
  await startCorpusCoverage('kb-1');
  expect(request.post).toHaveBeenCalledWith(url, { data: {} });
});

it('starts with the picked map', async () => {
  await startCorpusCoverage('kb-1', 'music');
  expect(request.post).toHaveBeenCalledWith(url, {
    data: { symbol_map: 'music' },
  });
});

it('reads without a map for Auto and with the picked map otherwise', async () => {
  await getCorpusCoverage('kb-1');
  await getCorpusCoverage('kb-1', 'music');
  expect(jest.mocked(request.get).mock.calls).toEqual([
    [url, { params: {} }],
    [url, { params: { symbol_map: 'music' } }],
  ]);
});
