import message from '@/components/ui/message';
import {
  KnowledgeApiAction,
  useKnowledgeBaseId,
} from '@/hooks/use-knowledge-request';
import i18n from '@/locales/config';
import { updateKb } from '@/services/knowledge-service';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { omit } from 'lodash';
import { ForkDatasetKeys } from './fork-dataset-keys';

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
          queryKey: ForkDatasetKeys.pipelineConfiguration(kbId),
        });
        if (shouldFetchList) {
          queryClient.invalidateQueries({
            queryKey: ForkDatasetKeys.listByPage(),
          });
        } else {
          queryClient.invalidateQueries({ queryKey: ForkDatasetKeys.detail() });
        }
      }
      return data;
    },
  });

  return { data, loading, saveKnowledgeConfiguration: mutateAsync };
};
