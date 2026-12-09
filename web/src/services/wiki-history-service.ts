import { restAPIv1 } from '@/utils/api';
import { registerNextServer } from '@/utils/register-server';

const WikiHistoryApi = {
  listWikiCommits: (datasetId: string) =>
    `${restAPIv1}/datasets/${datasetId}/commits`,
  getWikiCommit: (datasetId: string, commitId: string) =>
    `${restAPIv1}/datasets/${datasetId}/commits/${commitId}`,
};

const methods = {
  listWikiCommits: {
    url: ({ datasetId }: { datasetId: string }) =>
      WikiHistoryApi.listWikiCommits(datasetId),
    method: 'get',
  },
  getWikiCommit: {
    url: ({ datasetId, commitId }: { datasetId: string; commitId: string }) =>
      WikiHistoryApi.getWikiCommit(datasetId, commitId),
    method: 'get',
  },
} as const;

const wikiHistoryService = registerNextServer<keyof typeof methods>(methods);

/**
 * GET /api/v1/datasets/:dataset_id/commits?slug=<page_type>/<slug>: the Go
 * handler splits the page type off the slug at the first `/`.
 */
export const listWikiCommits = (
  datasetId: string,
  pageType: string,
  slug: string,
) =>
  wikiHistoryService.listWikiCommits(
    {
      datasetId,
      params: {
        slug: slug.startsWith(`${pageType}/`) ? slug : `${pageType}/${slug}`,
      },
    },
    true,
  );

/** GET /api/v1/datasets/:dataset_id/commits/:commit_id (page-edit detail). */
export const getWikiCommit = (datasetId: string, commitId: string) =>
  wikiHistoryService.getWikiCommit({ datasetId, commitId }, true);
