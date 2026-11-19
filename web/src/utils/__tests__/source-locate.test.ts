import { supportsSourceLocate } from '../source-locate';

describe('supportsSourceLocate', () => {
  it('accepts pdf and excel extensions case-insensitively', () => {
    expect(supportsSourceLocate('pdf')).toBe(true);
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
