import { useArtifactPermissions } from '@/ee/pages/dataset/compilation/use-artifact-permissions';
import { useFetchDocumentsByIds } from '@/hooks/use-document-request';
import { useFetchArtifactPage } from '@/hooks/use-knowledge-request';
import { useFetchWikiCommit } from '@/hooks/use-wiki-history-request';
import { Docagg } from '@/interfaces/database/chat';
import { IArtifact } from '@/interfaces/database/dataset';
import { IWikiCommit } from '@/interfaces/database/wiki-history';
import { downloadMarkdownFile } from '@/utils/file-util';
import type { WikiPageType } from '@/utils/wiki-link-util';
import { useCallback, useEffect, useMemo } from 'react';

import { useWikiEditor } from '../../hooks/use-wiki-editor';
import { useWikiLinkNavigation } from '../../hooks/use-wiki-link-navigation';
import { useCommitArtifact } from './use-commit-artifact';

type UseWikiDetailContentOptions = {
  selectedArtifact: IArtifact;
  selectedVersion: IWikiCommit | null;
  onSelectVersion: (version: IWikiCommit | null) => void;
  onSelectArtifact: (artifact: IArtifact) => void;
};

export function useWikiDetailContent({
  selectedArtifact,
  selectedVersion,
  onSelectVersion,
  onSelectArtifact,
}: UseWikiDetailContentOptions) {
  const isVersionView = !!selectedVersion;
  const selectedPageType = selectedArtifact.page_type ?? '';

  const { data: pageData, loading: pageLoading } = useFetchArtifactPage(
    isVersionView ? null : selectedArtifact,
  );
  const {
    data: commitDetail,
    loading: commitLoading,
    error: commitError,
  } = useFetchWikiCommit(selectedVersion?.id ?? null);

  // A fetch for another page or commit keeps the previous one's data in the
  // cache entry; show the skeleton until the selected one arrives.
  const isPageLoading =
    pageLoading &&
    (!pageData ||
      pageData.slug !== selectedArtifact.slug ||
      pageData.page_type !== selectedArtifact.page_type);
  const isCommitLoading =
    commitLoading && (!commitDetail || commitDetail.id !== selectedVersion?.id);

  const {
    currentEntry,
    previousEntry,
    canGoBack,
    push,
    goBack,
    reset,
    updateCurrentTitle,
  } = useWikiLinkNavigation();

  // Keep the current stack entry's title in sync with pageData.
  useEffect(() => {
    if (!currentEntry || !pageData) return;
    if (
      currentEntry.slug !== pageData.slug ||
      currentEntry.pageType !== pageData.page_type
    )
      return;
    updateCurrentTitle(pageData.title);
    // oxlint-disable-next-line react/exhaustive-deps
  }, [
    currentEntry?.slug,
    currentEntry?.pageType,
    pageData?.slug,
    pageData?.page_type,
    pageData?.title,
    updateCurrentTitle,
  ]);

  // When selectedArtifact changes from the left panel (not from our own
  // wiki-link navigation), reset the stack. Wiki-link clicks call push()
  // before onSelectArtifact(), so the current entry already matches by the
  // time this effect runs and we bail out. A page is (slug, page_type).
  useEffect(() => {
    if (isVersionView) return;
    if (
      currentEntry?.slug === selectedArtifact.slug &&
      currentEntry?.pageType === selectedPageType
    )
      return;

    reset({
      slug: selectedArtifact.slug,
      title: selectedArtifact.title,
      pageType: selectedPageType,
    });
    // oxlint-disable-next-line react/exhaustive-deps
  }, [
    isVersionView,
    selectedArtifact.slug,
    selectedArtifact.title,
    selectedPageType,
    currentEntry?.slug,
    currentEntry?.pageType,
    reset,
  ]);

  const content = isVersionView
    ? (commitDetail?.content_after ?? '')
    : (pageData?.content_md_rendered ?? '');

  const title =
    currentEntry?.title ||
    pageData?.title ||
    selectedArtifact.title ||
    currentEntry?.slug ||
    '';

  const displayedArtifact = currentEntry
    ? {
        slug: currentEntry.slug,
        title: currentEntry.title,
        page_type: currentEntry.pageType,
      }
    : selectedArtifact;

  const previousEntryTitle = previousEntry?.title || previousEntry?.slug;

  const pageKey = `${selectedPageType}/${selectedArtifact.slug}`;
  const editorKey = isVersionView
    ? `${pageKey}@${selectedVersion?.id}`
    : pageKey;

  const handleMarkdownLinkClick = useCallback(
    (pageType: WikiPageType, slug: string) => {
      if (currentEntry?.slug === slug && currentEntry?.pageType === pageType)
        return;

      // Sync the current entry's title from pageData before pushing a new
      // entry, so the title is preserved when this entry becomes the
      // "previous" entry for the back button.
      if (
        currentEntry &&
        pageData &&
        pageData.slug === currentEntry.slug &&
        pageData.page_type === currentEntry.pageType &&
        pageData.title
      ) {
        updateCurrentTitle(pageData.title);
      }

      push({ slug, title: '', pageType });
      onSelectArtifact({ slug, page_type: pageType, title: '' });
    },
    [push, onSelectArtifact, currentEntry, pageData, updateCurrentTitle],
  );

  const handleBack = useCallback(() => {
    if (!previousEntry) return;
    goBack();
    onSelectArtifact({
      slug: previousEntry.slug,
      page_type: previousEntry.pageType,
      title: previousEntry.title,
    });
  }, [goBack, previousEntry, onSelectArtifact]);

  const {
    editedContent,
    isDirty,
    handleContentChange,
    handleCancelEdit,
    handleMarkAsSaved,
  } = useWikiEditor({
    content,
    artifactSlug: editorKey,
  });

  const handleCommitSuccess = useCallback(() => {
    handleMarkAsSaved();
    if (isVersionView) {
      onSelectVersion(null);
    }
  }, [handleMarkAsSaved, isVersionView, onSelectVersion]);

  const { isOpen, open, setIsOpen, form, handleConfirm, isUpdating } =
    useCommitArtifact({
      editedContent,
      pageType: currentEntry?.pageType ?? selectedPageType,
      slug: currentEntry?.slug ?? selectedArtifact.slug,
      onSuccess: handleCommitSuccess,
    });

  const { documents } = useFetchDocumentsByIds(pageData?.source_doc_ids ?? []);

  const referenceDocuments = useMemo<Docagg[]>(() => {
    return documents.map((doc): Docagg => ({
      doc_id: doc.id,
      doc_name: doc.name,
      count: 0,
    }));
  }, [documents]);

  const handleExport = useCallback(() => {
    const filename = `${title ?? 'document'}.md`;
    downloadMarkdownFile(editedContent, filename);
  }, [title, editedContent]);

  const loading = isVersionView ? isCommitLoading : isPageLoading;
  const { canEdit } = useArtifactPermissions(pageData, isVersionView);

  return {
    isVersionView,
    title,
    displayedArtifact,
    displayedContent: content,
    selectedArtifact,
    selectedVersion,
    commitDetail,
    commitError: isVersionView ? commitError : null,
    canGoBack,
    previousEntry,
    previousEntryTitle,
    linkNavLoading: false,
    loading,
    editedContent,
    isDirty,
    canEdit,
    referenceDocuments,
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
    onSelectVersion,
  };
}
