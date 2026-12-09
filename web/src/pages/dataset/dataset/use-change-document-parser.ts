import { useSetModalState } from '@/hooks/common-hooks';
import {
  DocumentKeys,
  useRunDocument,
  useSetDocumentPipelineParser,
} from '@/hooks/use-document-request';
import { useFetchKnowledgeBaseConfiguration } from '@/hooks/use-knowledge-request';
import { useQueryClient } from '@tanstack/react-query';
import { IDocumentInfo } from '@/interfaces/database/document';
import { IChangeParserRequestBody } from '@/interfaces/request/document';
import { useCallback, useState } from 'react';
import { useSetForkDocumentParser } from './fork-profile/use-set-fork-document-parser';

export const useChangeDocumentParser = () => {
  const queryClient = useQueryClient();
  const { setDocumentPipelineParser, loading } = useSetDocumentPipelineParser();
  const { setForkDocumentParser, loading: forkParserLoading } =
    useSetForkDocumentParser();
  const { data: knowledgeDetails } = useFetchKnowledgeBaseConfiguration();
  const isForkProfile = !!knowledgeDetails?.fork_profile;
  const { runDocumentByIds } = useRunDocument();
  const [record, setRecord] = useState<IDocumentInfo>({} as IDocumentInfo);

  const {
    visible: changeParserVisible,
    hideModal: hideChangeParserModal,
    showModal: showChangeParserModal,
  } = useSetModalState();

  const {
    visible: reparseVisible,
    hideModal: hideReparseModal,
    showModal: showReparseModal,
  } = useSetModalState();

  const onChangeParserOk = useCallback(
    async (parserConfigInfo: IChangeParserRequestBody) => {
      if (record?.id && record?.dataset_id) {
        // A fork-profile document saves the fork chunk-method dialog's
        // values; any other document saves the pipeline-shaped config.
        const ret = isForkProfile
          ? await setForkDocumentParser({
              parserId: parserConfigInfo.parser_id,
              documentId: record.id,
              datasetId: record.dataset_id,
              parserConfig: parserConfigInfo.parser_config,
            })
          : await setDocumentPipelineParser({
              parserId: parserConfigInfo.parser_id,
              pipelineId: parserConfigInfo.pipeline_id || '',
              pipelineVersionId: parserConfigInfo.pipeline_version_id || '',
              documentId: record.id,
              datasetId: record.dataset_id,
              parserConfig: parserConfigInfo.parser_config,
              parserConfigDefaults: parserConfigInfo.parser_config_defaults,
              parse_type: parserConfigInfo.parse_type,
            });
        if (ret === 0) {
          // Refresh the document list so the reopened dialog reflects the newly
          // pinned version instead of the stale record (design section 8).
          queryClient.invalidateQueries({ queryKey: DocumentKeys.all() });
          hideChangeParserModal();
          // The fork's document PATCH resets a changed parser itself, so
          // only an upstream document asks before re-parsing.
          if (!isForkProfile && record.chunk_count > 0) {
            showReparseModal();
          }
        }
      }
    },
    [
      record?.id,
      record?.dataset_id,
      isForkProfile,
      setForkDocumentParser,
      record?.chunk_count,
      queryClient,
      setDocumentPipelineParser,
      hideChangeParserModal,
      showReparseModal,
    ],
  );

  // Chunks exist and the parser settings just changed, so ask before dropping
  // them and re-ingesting with the saved settings.
  const confirmReparse = useCallback(async () => {
    if (record?.id) {
      try {
        await runDocumentByIds({
          documentIds: [record.id],
          run: 1,
          option: { delete: true, apply_kb: false },
        });
      } catch (error) {
        console.warn(error);
      }
    }
    hideReparseModal();
  }, [record, runDocumentByIds, hideReparseModal]);

  const handleShowChangeParserModal = useCallback(
    (row: IDocumentInfo) => {
      setRecord(row);
      showChangeParserModal();
    },
    [showChangeParserModal],
  );

  return {
    changeParserLoading: loading || forkParserLoading,
    onChangeParserOk,
    changeParserVisible,
    hideChangeParserModal,
    showChangeParserModal: handleShowChangeParserModal,
    changeParserRecord: record,
    reparseVisible,
    hideReparseModal,
    confirmReparse,
  };
};

export type UseChangeDocumentParserShowType = Pick<
  ReturnType<typeof useChangeDocumentParser>,
  'showChangeParserModal'
>;
