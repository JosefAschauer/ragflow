import { useFetchTenantInfo } from '@/hooks/use-user-setting-request';
import { renderHook } from '@testing-library/react';
import { ForkChunkMethods, useForkChunkMethodOptions } from '../chunk-methods';
import { useSelectChunkMethodList } from '../hooks';
import { symbolDomainOptions } from '../components/symbol-domain-options';

jest.mock('@/routes', () => ({ Routes: {} }));

// A populated builtin pipeline catalogue (Go ids such as "general") must
// never reach the fork method options.
jest.mock('@/hooks/use-user-setting-request', () => ({
  useFetchTenantInfo: jest.fn(),
  useSelectParserList: () => [
    { value: 'general', label: 'General' },
    { value: 'book', label: 'Book' },
  ],
}));

jest.mock('react-i18next', () => ({
  ...jest.requireActual('react-i18next'),
  useTranslation: () => ({ t: (key: string) => key }),
}));

describe('fork chunk method options', () => {
  it("offers the tenant's parser_ids in the fork's vocabulary", () => {
    jest.mocked(useFetchTenantInfo).mockReturnValue({
      data: { parser_ids: 'naive:General,qa:Q&A,tag:Tag' },
      loading: false,
    } as never);
    const { result } = renderHook(() => useForkChunkMethodOptions());

    expect(result.current).toEqual([
      { value: 'naive', label: 'General' },
      { value: 'qa', label: 'Q&A' },
      { value: 'tag', label: 'Tag' },
    ]);
  });

  it('falls back to the static list, never a pipeline id', () => {
    jest.mocked(useFetchTenantInfo).mockReturnValue({
      data: { parser_ids: '' },
      loading: false,
    } as never);
    const { result } = renderHook(() => useForkChunkMethodOptions());

    expect(result.current.map((x) => x.value)).toEqual([...ForkChunkMethods]);
    expect(result.current.map((x) => x.value)).not.toContain('general');
  });
});

describe('fork settings method select', () => {
  it('lists the fork methods without the hidden ones, with a populated catalogue', () => {
    jest.mocked(useFetchTenantInfo).mockReturnValue({
      data: { parser_ids: 'naive:General,resume:Resume,book:Book' },
      loading: false,
    } as never);
    const { result } = renderHook(() => useSelectChunkMethodList());

    expect(result.current).toEqual([
      { value: 'naive', label: 'General' },
      { value: 'book', label: 'Book' },
    ]);
  });
});

describe('symbol domain options', () => {
  it('keeps a stored domain the server no longer lists', () => {
    expect(symbolDomainOptions(['math', 'tcm'], 'astrology')).toEqual([
      { label: 'None', value: '' },
      { label: 'math', value: 'math' },
      { label: 'tcm', value: 'tcm' },
      { label: 'astrology', value: 'astrology' },
    ]);
    expect(symbolDomainOptions(['tcm'], 'tcm')).toHaveLength(2);
    expect(symbolDomainOptions(['tcm'], '')).toHaveLength(2);
  });
});
