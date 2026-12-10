import { openCitedDocument, supportsSourceLocate } from '../source-locate';

describe('openCitedDocument (RC-203 review F3)', () => {
  let open: jest.SpyInstance;
  beforeEach(() => {
    open = jest.spyOn(window, 'open').mockImplementation(() => null);
  });
  afterEach(() => open.mockRestore());

  it.each([
    [
      'web page url',
      'html',
      'https://x/p',
      ['https://x/p', '_blank', 'noopener,noreferrer'],
    ],
    [
      'stored file url',
      'zip',
      '/files/1',
      ['/document/d1?ext=zip&resource=document', '_blank'],
    ],
    [
      'htm without url',
      'htm',
      undefined,
      ['/document/d1?ext=htm&resource=document', '_blank'],
    ],
    [
      'HTML without url',
      'HTML',
      undefined,
      ['/document/d1?ext=HTML&resource=document', '_blank'],
    ],
  ])('opens a %s', (_shape, ext, url, args) => {
    openCitedDocument('d1', ext, url);
    expect(open).toHaveBeenCalledWith(...args);
  });

  it('does nothing for another type without url', () => {
    openCitedDocument('d1', 'zip', undefined);
    expect(open).not.toHaveBeenCalled();
  });
});

describe('supportsSourceLocate', () => {
  it('accepts supported document extensions case-insensitively', () => {
    expect(supportsSourceLocate('pdf')).toBe(true);
    expect(supportsSourceLocate('docx')).toBe(true);
    expect(supportsSourceLocate('XLSX')).toBe(true);
    expect(supportsSourceLocate('xls')).toBe(true);
  });

  it('accepts docx and epub previews', () => {
    expect(supportsSourceLocate('docx')).toBe(true);
    expect(supportsSourceLocate('epub')).toBe(true);
  });

  it('rejects html, unsupported and missing extensions', () => {
    expect(supportsSourceLocate('html')).toBe(false);
    // RC-203: htm is the same web page type; the drawer cannot render either.
    expect(supportsSourceLocate('htm')).toBe(false);
    expect(supportsSourceLocate('HTM')).toBe(false);
    expect(supportsSourceLocate('exe')).toBe(false);
    expect(supportsSourceLocate(undefined)).toBe(false);
  });
});
