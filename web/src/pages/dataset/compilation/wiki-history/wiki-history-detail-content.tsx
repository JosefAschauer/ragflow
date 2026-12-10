import { IArtifact } from '@/interfaces/database/dataset';
import { useState } from 'react';

import { useWikiDetailContent } from './hooks/use-wiki-detail-content';
import { useWikiVersion } from './hooks/use-wiki-version';
import { WikiCommitModal } from './wiki-commit-modal';
import { WikiDetailEditorPanel } from './wiki-detail-editor-panel';
import { WikiDetailHeader } from './wiki-detail-header';
import { WikiDetailToolbar } from './wiki-detail-toolbar';

type WikiHistoryDetailContentProps = {
  selectedArtifact: IArtifact;
  onSelectArtifact: (artifact: IArtifact) => void;
  /** Counts the left-panel selects; each one returns to the live view. */
  leftPanelSelectCount?: number;
};

/**
 * Wiki page with its per-page version history (lab D1). It takes the props of
 * the `@/ee/pages/dataset/compilation/wiki-detail-content` seam and owns the
 * selected version, which belongs to one page: a different page, by
 * (slug, page_type), returns to the live view, and so does every left-panel
 * select, a re-click of the open page included.
 */
export function WikiHistoryDetailContent({
  selectedArtifact,
  onSelectArtifact,
  leftPanelSelectCount,
}: WikiHistoryDetailContentProps) {
  const { selectedVersion, selectVersion, clearVersion } = useWikiVersion();

  // The page the version belongs to. A different page or a left-panel select
  // clears the version during render, so no commit shows the new page with the
  // previous page's version.
  const [versionPage, setVersionPage] = useState({
    slug: selectedArtifact.slug,
    pageType: selectedArtifact.page_type,
    selectCount: leftPanelSelectCount,
  });
  if (
    versionPage.slug !== selectedArtifact.slug ||
    versionPage.pageType !== selectedArtifact.page_type ||
    versionPage.selectCount !== leftPanelSelectCount
  ) {
    setVersionPage({
      slug: selectedArtifact.slug,
      pageType: selectedArtifact.page_type,
      selectCount: leftPanelSelectCount,
    });
    clearVersion();
  }

  const {
    isVersionView,
    title,
    displayedArtifact,
    commitDetail,
    commitError,
    canGoBack,
    previousEntryTitle,
    linkNavLoading,
    loading,
    editedContent,
    referenceDocuments,
    isDirty,
    canEdit,
    isOpen,
    open,
    setIsOpen,
    form,
    handleConfirm,
    isUpdating,
    handleCancelEdit,
    handleContentChange,
    handleMarkdownLinkClick,
    handleBack,
    handleExport,
  } = useWikiDetailContent({
    selectedArtifact,
    selectedVersion,
    onSelectVersion: selectVersion,
    onSelectArtifact,
  });

  const toolbar = (
    <WikiDetailToolbar
      isDirty={isDirty}
      canEdit={canEdit}
      selectedArtifact={selectedArtifact}
      selectedVersion={selectedVersion}
      onCancelEdit={handleCancelEdit}
      onCommitClick={open}
      onExport={handleExport}
      onSelectVersion={selectVersion}
    />
  );

  return (
    <section className="size-full min-w-0 flex flex-col" aria-busy={loading}>
      <WikiDetailHeader
        title={title}
        displayedArtifact={displayedArtifact}
        commitDetail={commitDetail}
        isVersionView={isVersionView}
        loading={loading}
        toolbar={toolbar}
        canGoBack={canGoBack}
        previousEntryTitle={previousEntryTitle}
        linkNavLoading={linkNavLoading}
        onBack={handleBack}
      />

      <WikiDetailEditorPanel
        loading={loading}
        error={commitError}
        editedContent={editedContent}
        referenceDocuments={referenceDocuments}
        isVersionView={isVersionView}
        canEdit={canEdit}
        commitDetail={commitDetail}
        onContentChange={handleContentChange}
        onWikiLinkClick={handleMarkdownLinkClick}
      />

      <WikiCommitModal
        open={isOpen}
        onOpenChange={setIsOpen}
        form={form}
        onConfirm={handleConfirm}
        loading={isUpdating}
      />
    </section>
  );
}
