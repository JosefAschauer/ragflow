import { useUpdateArtifactPage } from '@/hooks/use-knowledge-request';
import { useInvalidateWikiCommits } from '@/hooks/use-wiki-history-request';
import { zodResolver } from '@hookform/resolvers/zod';
import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { z } from 'zod';

import type { CommitFormValues } from '../interface';

type UseCommitArtifactParams = {
  editedContent: string;
  pageType: string;
  slug: string;
  onSuccess?: () => void;
};

export function useCommitArtifact({
  editedContent,
  pageType,
  slug,
  onSuccess,
}: UseCommitArtifactParams) {
  const { t } = useTranslation();
  const { updateArtifactPage, loading: isUpdating } = useUpdateArtifactPage();
  const invalidateWikiCommits = useInvalidateWikiCommits();
  const [isOpen, setIsOpen] = useState(false);
  // The page on screen, set by every commit; a save that resolves later
  // compares against it.
  const shownPage = useRef({ pageType, slug });
  useLayoutEffect(() => {
    shownPage.current = { pageType, slug };
  });

  const CommitFormSchema = useMemo(
    () =>
      z.object({
        comments: z.string().min(1, {
          message: t('knowledgeCompilation.versionContentRequired'),
        }),
      }),
    [t],
  );

  const form = useForm<CommitFormValues>({
    resolver: zodResolver(CommitFormSchema),
    defaultValues: { comments: '' },
  });

  const open = useCallback(() => {
    form.reset({ comments: '' });
    setIsOpen(true);
  }, [form]);

  const handleConfirm = useCallback(
    async (values: CommitFormValues) => {
      if (!pageType || !slug) return;

      const result = await updateArtifactPage({
        pageType,
        slug,
        body: {
          content_md: editedContent,
          comments: values.comments,
        },
      });

      if (result?.code === 0) {
        // The save wrote a new page-edit commit: refetch the history list.
        invalidateWikiCommits(pageType, slug);
        // The dirty state and the modal belong to the page on screen: leave
        // them alone when the user has switched pages meanwhile.
        if (
          shownPage.current.pageType === pageType &&
          shownPage.current.slug === slug
        ) {
          onSuccess?.();
          setIsOpen(false);
        }
      }
    },
    [
      editedContent,
      invalidateWikiCommits,
      onSuccess,
      pageType,
      slug,
      updateArtifactPage,
    ],
  );

  return {
    isOpen,
    open,
    setIsOpen,
    form,
    handleConfirm,
    isUpdating,
  };
}
