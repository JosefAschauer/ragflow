import { render } from '@testing-library/react';
import DocumentViewer from './index';

const mockPreviewHtmlFile = jest.fn();
let mockExt: string | null = null;

jest.mock('react-router', () => ({
  useParams: () => ({ id: 'doc-1' }),
  useSearchParams: () => [
    new URLSearchParams(mockExt === null ? '' : `ext=${mockExt}`),
  ],
}));
jest.mock('@/utils/file-util', () => ({
  previewHtmlFile: (...args: unknown[]) => mockPreviewHtmlFile(...args),
}));
jest.mock('@/utils/api', () => ({ restAPIv1: '/api/v1' }));
jest.mock('@/components/document-preview/doc-preview', () => ({
  DocPreviewer: () => null,
}));
jest.mock('@/components/document-preview/epub-preview', () => ({
  EpubPreviewer: () => null,
}));
jest.mock('@/components/document-preview/excel-preview', () => ({
  ExcelCsvPreviewer: () => null,
}));
jest.mock('@/components/document-preview/image-preview', () => ({
  ImagePreviewer: () => null,
}));
jest.mock('@/components/document-preview/md', () => () => null);
jest.mock('@/components/document-preview/pdf-preview', () => () => null);
jest.mock('@/components/document-preview/ppt-preview', () => ({
  PptPreviewer: () => null,
}));
jest.mock('@/components/document-preview/txt-preview', () => ({
  TxtPreviewer: () => null,
}));
jest.mock('@/components/document-preview/csv-preview', () => () => null);

describe('DocumentViewer web pages (RC-203)', () => {
  beforeEach(() => mockPreviewHtmlFile.mockClear());

  it.each(['html', 'htm', 'HTM'])(
    'opens a %s document as a web page',
    (ext) => {
      mockExt = ext;
      render(<DocumentViewer />);
      expect(mockPreviewHtmlFile).toHaveBeenCalledWith('doc-1', 'document');
    },
  );

  it('renders other types in place', () => {
    mockExt = 'pdf';
    render(<DocumentViewer />);
    expect(mockPreviewHtmlFile).not.toHaveBeenCalled();
  });
});
