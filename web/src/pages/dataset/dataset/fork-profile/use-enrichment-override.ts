import { useSetModalState } from '@/hooks/common-hooks';
import { IDocumentInfo } from '@/interfaces/database/document';
import { useCallback, useState } from 'react';
import { useSetForkDocumentParser } from './use-set-fork-document-parser';

export type EnrichmentOverrideSubmit = {
  parserConfig: Record<string, boolean>;
  resetKeys: string[];
};

/**
 * Per-document artifact-enrichment override of a fork-profile document.
 * Sends only parser_config and the reset keys (the keys set to "inherit
 * dataset", deleted server side) — no chunk method, so no reparse.
 */
export const useEnrichmentOverride = () => {
  const { setForkDocumentParser, loading } = useSetForkDocumentParser();
  const [record, setRecord] = useState<IDocumentInfo>({} as IDocumentInfo);
  const {
    visible: enrichmentOverrideVisible,
    hideModal: hideEnrichmentOverrideModal,
    showModal,
  } = useSetModalState();

  const onEnrichmentOverrideOk = useCallback(
    async ({ parserConfig, resetKeys }: EnrichmentOverrideSubmit) => {
      if (!record?.id || !record?.dataset_id) {
        return;
      }
      const ret = await setForkDocumentParser({
        parserId: '',
        documentId: record.id,
        datasetId: record.dataset_id,
        parserConfig,
        resetKeys,
      });
      if (ret === 0) {
        hideEnrichmentOverrideModal();
      }
    },
    [
      record?.id,
      record?.dataset_id,
      setForkDocumentParser,
      hideEnrichmentOverrideModal,
    ],
  );

  const showEnrichmentOverrideModal = useCallback(
    (row: IDocumentInfo) => {
      setRecord(row);
      showModal();
    },
    [showModal],
  );

  return {
    enrichmentOverrideLoading: loading,
    enrichmentOverrideVisible,
    hideEnrichmentOverrideModal,
    showEnrichmentOverrideModal,
    onEnrichmentOverrideOk,
    enrichmentOverrideRecord: record,
  };
};

export type UseEnrichmentOverrideShowType = Pick<
  ReturnType<typeof useEnrichmentOverride>,
  'showEnrichmentOverrideModal'
>;
