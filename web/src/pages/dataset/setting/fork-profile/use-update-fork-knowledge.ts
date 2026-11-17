import message from '@/components/ui/message';
import {
  DatasetPipelineConfigurationKeys,
  KnowledgeApiAction,
  useKnowledgeBaseId,
} from '@/hooks/use-knowledge-request';
import i18n from '@/locales/config';
import { updateKb } from '@/services/knowledge-service';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { omit } from 'lodash';

/**
 * The dataset update of a fork-profile dataset: the caller builds the fork
 * body (the settings form, the rename dialog) and it is sent as it is;
 * kb_id only names the dataset. Upstream datasets save through upstream's
 * useUpdateKnowledge, which reshapes the body for upstream's route.
 */
export const useUpdateForkKnowledge = (shouldFetchList = false) => {
  const knowledgeBaseId = useKnowledgeBaseId();
  const queryClient = useQueryClient();

  const {
    data,
    isPending: loading,
    mutateAsync,
  } = useMutation({
    mutationKey: [KnowledgeApiAction.SaveKnowledge],
    mutationFn: async (params: { kb_id?: string; [key: string]: any }) => {
      const kbId = params?.kb_id || knowledgeBaseId;
      const requestBody = omit(params, ['kb_id']);

      const { data = {} } = await updateKb(kbId, requestBody);
      if (data.code === 0) {
        message.success(i18n.t(`message.updated`));
        queryClient.invalidateQueries({
          queryKey: DatasetPipelineConfigurationKeys.detail(kbId),
        });
        if (shouldFetchList) {
          queryClient.invalidateQueries({
            queryKey: [KnowledgeApiAction.FetchKnowledgeListByPage],
          });
        } else {
          queryClient.invalidateQueries({ queryKey: ['fetchKnowledgeDetail'] });
        }
      }
      return data;
    },
  });

  return { data, loading, saveKnowledgeConfiguration: mutateAsync };
};
