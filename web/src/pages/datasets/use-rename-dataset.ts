import { useSetModalState } from '@/hooks/common-hooks';
import { useUpdateKnowledge } from '@/hooks/use-knowledge-request';
import { IDataset } from '@/interfaces/database/dataset';
import { useUpdateForkKnowledge } from '@/pages/dataset/setting/fork-profile/use-update-fork-knowledge';
import { useCallback, useState } from 'react';

export const useRenameDataset = () => {
  const [dataset, setDataset] = useState<IDataset>({} as IDataset);
  const {
    visible: datasetRenameVisible,
    hideModal: hideDatasetRenameModal,
    showModal: showDatasetRenameModal,
  } = useSetModalState();
  const upstream = useUpdateKnowledge(true);
  const fork = useUpdateForkKnowledge(true);
  const loading = upstream.loading || fork.loading;

  const onDatasetRenameOk = useCallback(
    async (name: string) => {
      // A fork-profile dataset (the list row carries fork_profile) saves
      // through the fork's update, every other dataset through upstream's.
      const saveKnowledgeConfiguration = dataset.fork_profile
        ? fork.saveKnowledgeConfiguration
        : upstream.saveKnowledgeConfiguration;
      const ret = await saveKnowledgeConfiguration({
        kb_id: dataset.id,
        name,
      });

      if (ret.code === 0) {
        hideDatasetRenameModal();
      }
    },
    [
      fork.saveKnowledgeConfiguration,
      upstream.saveKnowledgeConfiguration,
      dataset,
      hideDatasetRenameModal,
    ],
  );

  const handleShowDatasetRenameModal = useCallback(
    async (record: IDataset) => {
      setDataset(record);
      showDatasetRenameModal();
    },
    [showDatasetRenameModal],
  );

  return {
    datasetRenameLoading: loading,
    initialDatasetName: dataset?.name,
    onDatasetRenameOk,
    datasetRenameVisible,
    hideDatasetRenameModal,
    showDatasetRenameModal: handleShowDatasetRenameModal,
  };
};
