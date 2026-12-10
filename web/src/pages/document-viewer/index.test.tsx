import { render, screen } from '@testing-library/react';
import DocumentViewer from './index';

/*
 * A web page (html/htm in any case, RC-203) opens in the sandboxed
 * HtmlPreviewer on the document's preview endpoint; other types render in
 * their own previewer.
 */

let mockExt: string | null = null;

jest.mock('react-router', () => ({
  useParams: () => ({ id: 'doc-1' }),
  useSearchParams: () => [
    new URLSearchParams(mockExt === null ? '' : `ext=${mockExt}`),
  ],
}));
jest.mock('@/utils/api', () => ({ restAPIv1: '/api/v1' }));
jest.mock('@/components/document-preview/doc-preview', () => ({
  DocPreviewer: () => null,
}));
jest.mock('@/components/document-preview/eml-preview', () => ({
  EmlPreviewer: () => null,
}));
jest.mock('@/components/document-preview/epub-preview', () => ({
  EpubPreviewer: () => null,
}));
jest.mock('@/components/document-preview/excel-preview', () => ({
  ExcelCsvPreviewer: () => null,
}));
jest.mock('@/components/document-preview/html-preview', () => ({
  HtmlPreviewer: ({ url }: { url: string }) => (
    <div data-testid="html-previewer" data-url={url} />
  ),
}));
jest.mock('@/components/document-preview/image-preview', () => ({
  ImagePreviewer: () => null,
}));
jest.mock('@/components/document-preview/md', () => () => null);
jest.mock('@/components/document-preview/pdf-preview', () => () => (
  <div data-testid="pdf-previewer" />
));
jest.mock('@/components/document-preview/ppt-preview', () => ({
  PptPreviewer: () => null,
}));
jest.mock('@/components/document-preview/txt-preview', () => ({
  TxtPreviewer: () => null,
}));
jest.mock('@/components/document-preview/csv-preview', () => () => null);

describe('DocumentViewer web pages (RC-203)', () => {
  it.each(['html', 'htm', 'HTM'])(
    'opens a %s document in the HtmlPreviewer',
    (ext) => {
      mockExt = ext;
      render(<DocumentViewer />);
      expect(screen.getByTestId('html-previewer')).toHaveAttribute(
        'data-url',
        '/api/v1/documents/doc-1/preview',
      );
    },
  );

  it('renders other types in place', () => {
    mockExt = 'pdf';
    render(<DocumentViewer />);
    expect(screen.getByTestId('pdf-previewer')).toBeInTheDocument();
    expect(screen.queryByTestId('html-previewer')).not.toBeInTheDocument();
  });
});
