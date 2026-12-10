import { useKnowledgeBaseId } from '@/hooks/use-knowledge-request';
import { IArtifact } from '@/interfaces/database/dataset';
import {
  IWikiCommitDetail,
  IWikiCommitListResponse,
} from '@/interfaces/database/wiki-history';
import {
  getWikiCommit,
  listWikiCommits,
} from '@/services/wiki-history-service';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';

export const enum WikiHistoryApiAction {
  FetchWikiCommits = 'fetchWikiHistoryCommits',
  FetchWikiCommit = 'fetchWikiHistoryCommit',
}

export const WikiHistoryKeys = {
  list: (datasetId: string, pageType: string, slug: string) =>
    [WikiHistoryApiAction.FetchWikiCommits, datasetId, pageType, slug] as const,
  detail: (datasetId: string, commitId: string) =>
    [WikiHistoryApiAction.FetchWikiCommit, datasetId, commitId] as const,
};

// Only `code === 0` is success. The Go handler answers errors as HTTP 200 with
// a non-zero code, and next-request resolves those, so the query function
// raises them itself. No retry: next-request toasts every non-zero answer.

export const useFetchWikiCommits = (
  artifact: IArtifact | null,
  enabled = true,
) => {
  const knowledgeBaseId = useKnowledgeBaseId();
  const pageType = artifact?.page_type ?? '';
  const slug = artifact?.slug ?? '';

  const {
    data,
    isFetching: loading,
    isError,
    error,
  } = useQuery<IWikiCommitListResponse>({
    queryKey: WikiHistoryKeys.list(knowledgeBaseId, pageType, slug),
    enabled: !!knowledgeBaseId && !!artifact && !!pageType && !!slug && enabled,
    gcTime: 0,
    retry: false,
    queryFn: async () => {
      const { data: body } = await listWikiCommits(
        knowledgeBaseId,
        pageType,
        slug,
      );
      if (body?.code !== 0) {
        throw new Error(body?.message ?? '');
      }
      return body.data;
    },
  });

  return {
    commits: data?.commits ?? [],
    total: data?.total ?? 0,
    loading,
    isError,
    error,
  };
};

export function useFetchWikiCommit(commitId: string | null) {
  const knowledgeBaseId = useKnowledgeBaseId();

  const {
    data,
    isFetching: loading,
    isError,
    error,
  } = useQuery<IWikiCommitDetail | null>({
    queryKey: WikiHistoryKeys.detail(knowledgeBaseId, commitId ?? ''),
    enabled: !!knowledgeBaseId && !!commitId,
    gcTime: 0,
    retry: false,
    queryFn: async () => {
      const { data: body } = await getWikiCommit(knowledgeBaseId, commitId!);
      if (body?.code !== 0) {
        throw new Error(body?.message ?? '');
      }
      return body.data ?? null;
    },
  });

  return { data, loading, isError, error };
}

/** Refetches the page's history list; call only after a successful save. */
export function useInvalidateWikiCommits() {
  const knowledgeBaseId = useKnowledgeBaseId();
  const queryClient = useQueryClient();

  return useCallback(
    (pageType: string, slug: string) =>
      queryClient.invalidateQueries({
        queryKey: WikiHistoryKeys.list(knowledgeBaseId, pageType, slug),
      }),
    [knowledgeBaseId, queryClient],
  );
}
