import {
  DatasetPipelineConfigurationKeys,
  KnowledgeApiAction,
} from '@/hooks/use-knowledge-request';

/**
 * Query keys the fork dataset hooks invalidate. They are the keys upstream's
 * dataset queries are cached under (use-knowledge-request.ts), so a fork
 * create or save refreshes the same lists and details upstream's do.
 */
export const ForkDatasetKeys = {
  list: () => [KnowledgeApiAction.FetchKnowledgeList] as const,
  listByPage: () => [KnowledgeApiAction.FetchKnowledgeListByPage] as const,
  detail: () => ['fetchKnowledgeDetail'] as const,
  pipelineConfiguration: (kbId: string) =>
    DatasetPipelineConfigurationKeys.detail(kbId),
};
