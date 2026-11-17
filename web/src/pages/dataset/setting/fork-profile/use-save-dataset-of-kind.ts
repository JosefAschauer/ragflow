import message from '@/components/ui/message';
import { useSetModalState } from '@/hooks/common-hooks';
import { useNavigatePage } from '@/hooks/logic-hooks/navigate-hooks';
import { KnowledgeApiAction } from '@/hooks/use-knowledge-request';
import i18n from '@/locales/config';
import api from '@/utils/api';
import request from '@/utils/request';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';

/** The two dataset kinds the create dialog offers. */
export type DatasetKind = 'fork' | 'upstream';

/**
 * POST /api/v1/datasets?dataset_kind=<kind>: the body is the chosen form's
 * values as they are; the kind travels in the query, never in the body.
 */
export const createDatasetOfKind = (
  body: Record<string, any>,
  kind: DatasetKind,
) =>
  request(api.createKb, {
    method: 'post',
    data: body,
    params: { dataset_kind: kind },
  });

/**
 * The create flow of the datasets page: same return shape as upstream's
 * useSaveKnowledge, with onCreateOk taking the kind the user chose.
 */
export const useSaveDatasetOfKind = () => {
  const { visible, hideModal, showModal } = useSetModalState();
  const { navigateToDataset } = useNavigatePage();
  const queryClient = useQueryClient();

  const { isPending: loading, mutateAsync } = useMutation({
    mutationKey: [KnowledgeApiAction.CreateKnowledge],
    mutationFn: async ({
      body,
      kind,
    }: {
      body: Record<string, any>;
      kind: DatasetKind;
    }) => {
      const { data = {} } = await createDatasetOfKind(body, kind);
      if (data.code === 0) {
        message.success(i18n.t('message.created'));
        queryClient.invalidateQueries({
          queryKey: [KnowledgeApiAction.FetchKnowledgeList],
        });
      }
      return data;
    },
  });

  const onCreateOk = useCallback(
    async (body: Record<string, any>, kind: DatasetKind) => {
      const ret = await mutateAsync({ body, kind });

      if (ret?.code === 0) {
        hideModal();
        navigateToDataset(ret.data.id)();
      }
    },
    [mutateAsync, hideModal, navigateToDataset],
  );

  return {
    loading,
    onCreateOk,
    visible,
    hideModal,
    showModal,
  };
};
