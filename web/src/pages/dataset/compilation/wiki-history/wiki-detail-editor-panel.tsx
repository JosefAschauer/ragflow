import { useTranslation } from 'react-i18next';

import MarkdownEditor from '@/components/markdown-editor';
import { ReferenceDocumentList } from '@/components/next-message-item/reference-document-list';
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from '@/components/ui/resizable';
import { Skeleton } from '@/components/ui/skeleton';
import type { Docagg } from '@/interfaces/database/chat';
import type { IWikiCommitDetail } from '@/interfaces/database/wiki-history';
import type { WikiPageType } from '@/utils/wiki-link-util';

import { WikiHistoryErrorState } from './wiki-history-error-state';
import { WikiVersionDiffPanel } from './wiki-version-diff-panel';

type WikiDetailEditorPanelProps = {
  loading: boolean;
  error: Error | null;
  editedContent: string;
  referenceDocuments: Docagg[];
  isVersionView: boolean;
  canEdit: boolean;
  commitDetail: IWikiCommitDetail | null | undefined;
  onContentChange: (value: string) => void;
  onWikiLinkClick: (pageType: WikiPageType, slug: string) => void;
};

function WikiPageSkeleton() {
  return (
    <div className="py-6" aria-hidden="true" data-testid="wiki-page-skeleton">
      <div className="space-y-3">
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-4/5" />
        <Skeleton className="h-4 w-3/5" />
      </div>
      <Skeleton className="mt-8 h-7 w-2/5" />
      <div className="mt-5 space-y-3">
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-10/12" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-2/3" />
      </div>
    </div>
  );
}

export function WikiDetailEditorPanel({
  loading,
  error,
  editedContent,
  referenceDocuments,
  isVersionView,
  canEdit,
  commitDetail,
  onContentChange,
  onWikiLinkClick,
}: WikiDetailEditorPanelProps) {
  const { t } = useTranslation();

  const renderContent = () => {
    if (loading) {
      return <WikiPageSkeleton />;
    }
    if (error) {
      return <WikiHistoryErrorState error={error} />;
    }
    return (
      <MarkdownEditor
        content={editedContent}
        onChange={onContentChange}
        onWikiLinkClick={onWikiLinkClick}
        readOnly={!canEdit}
      />
    );
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col border-t border-border-button">
      <ResizablePanelGroup direction="horizontal" className="flex-1">
        <ResizablePanel minSize={30}>
          <div className="h-full min-w-0 overflow-y-auto px-8 pb-8 flex flex-col">
            {renderContent()}

            {!loading && referenceDocuments.length > 0 && (
              <div className="mt-8">
                <h3 className="text-sm font-medium text-text-secondary mb-3">
                  {t('knowledgeCompilation.sourceDocuments')}
                </h3>
                <ReferenceDocumentList list={referenceDocuments} />
              </div>
            )}
          </div>
        </ResizablePanel>

        {isVersionView && !loading && commitDetail && (
          <>
            <ResizableHandle withHandle />
            <ResizablePanel defaultSize={30} minSize={20}>
              <WikiVersionDiffPanel
                diff={commitDetail.diff}
                title={commitDetail.comments || commitDetail.title}
              />
            </ResizablePanel>
          </>
        )}
      </ResizablePanelGroup>
    </div>
  );
}
