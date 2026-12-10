import { render, screen, within } from '@testing-library/react';
import fs from 'fs';
import path from 'path';

import { WikiDetailEditorPanel } from '../wiki-detail-editor-panel';
import { WikiVersionDiffPanel } from '../wiki-version-diff-panel';

/*
 * D1: the version diff panel over the Go writer's diff (the wire fixture's
 * `diff`, asserted equal to unifiedDiff's output by
 * internal/service/file/file_commit_wire_diff_test.go).
 */

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}));

jest.mock('@/components/markdown-editor', () => ({
  __esModule: true,
  default: () => <textarea data-testid="markdown-editor" />,
}));

jest.mock('@/components/ui/resizable', () => ({
  ResizablePanelGroup: ({ children }: { children: any }) => (
    <div>{children}</div>
  ),
  ResizablePanel: ({ children }: { children: any }) => <div>{children}</div>,
  ResizableHandle: () => null,
}));

jest.mock('@/components/next-message-item/reference-document-list', () => ({
  ReferenceDocumentList: () => null,
}));

const WireDir = path.resolve(
  __dirname,
  '../../../../../../../internal/handler/testdata/wiki_commit_wire',
);
const Detail = JSON.parse(
  fs.readFileSync(path.join(WireDir, 'detail.golden.json'), 'utf8'),
).data;

const diffRows = (container: HTMLElement) =>
  Array.from(container.querySelectorAll('[data-diff-type]')).map((row) => [
    row.getAttribute('data-diff-type'),
    row.textContent,
  ]);

describe('WikiVersionDiffPanel', () => {
  it('renders the added and removed rows only: no header, hunk or context rows', () => {
    // The fixture diff carries headers, a hunk and context lines.
    expect(Detail.diff).toMatch(/^--- a\n\+\+\+ b\n@@ /);
    expect(Detail.diff).toContain('\n The market closes at noon.\n');

    const { container } = render(
      <WikiVersionDiffPanel diff={Detail.diff} title={Detail.comments} />,
    );

    expect(diffRows(container)).toStrictEqual([
      ['removed', 'The ferry leaves from pier four.'],
      ['added', 'The ferry leaves from pier nine.'],
      ['added', 'Lanterns are lit at dusk.'],
    ]);
    expect(screen.queryByText('The market closes at noon.')).toBeNull();
    expect(screen.queryByText(/^@@/)).toBeNull();
    expect(screen.queryByText(/^(---|\+\+\+)/)).toBeNull();
    expect(
      screen.queryByText('knowledgeCompilation.noDiffAvailable'),
    ).toBeNull();
  });

  it('an empty diff says so', () => {
    const { container } = render(<WikiVersionDiffPanel diff="" />);

    expect(
      screen.getByText('knowledgeCompilation.noDiffAvailable'),
    ).toBeVisible();
    expect(diffRows(container)).toStrictEqual([]);
  });
});

describe('the version view diff heading', () => {
  const renderPanel = (comments: string) =>
    render(
      <WikiDetailEditorPanel
        loading={false}
        error={null}
        editedContent={Detail.content_after}
        referenceDocuments={[]}
        isVersionView
        canEdit={false}
        commitDetail={{ ...Detail, comments }}
        onContentChange={() => {}}
        onWikiLinkClick={() => {}}
      />,
    );

  it('shows the commit comments', () => {
    renderPanel(Detail.comments);
    const panel = screen.getByTestId('wiki-version-diff-panel');
    expect(within(panel).getByRole('heading').textContent).toBe(
      Detail.comments,
    );
  });

  it('falls back to the commit title when the comments are empty', () => {
    renderPanel('');
    const panel = screen.getByTestId('wiki-version-diff-panel');
    expect(within(panel).getByRole('heading').textContent).toBe(Detail.title);
  });
});
