import { useSetModalState } from '@/hooks/common-hooks';
import { useSetDocumentPipelineParser } from '@/hooks/use-document-request';
import { useFetchKnowledgeBaseConfiguration } from '@/hooks/use-knowledge-request';
import { IDocumentInfo } from '@/interfaces/database/document';
import { IChangeParserRequestBody } from '@/interfaces/request/document';
import { useCallback, useState } from 'react';
import { useSetForkDocumentParser } from './fork-profile/use-set-fork-document-parser';

export const useChangeDocumentParser = () => {
  const { setDocumentPipelineParser, loading } = useSetDocumentPipelineParser();
  const { setForkDocumentParser, loading: forkParserLoading } =
    useSetForkDocumentParser();
  const { data: knowledgeDetails } = useFetchKnowledgeBaseConfiguration();
  const isForkProfile = !!knowledgeDetails?.fork_profile;
  const [record, setRecord] = useState<IDocumentInfo>({} as IDocumentInfo);

  const {
    visible: changeParserVisible,
    hideModal: hideChangeParserModal,
    showModal: showChangeParserModal,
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
              documentId: record.id,
              datasetId: record.dataset_id,
              parserConfig: parserConfigInfo.parser_config,
              parse_type: parserConfigInfo.parse_type,
            });
        if (ret === 0) {
          hideChangeParserModal();
        }
      }
    },
    [
      record?.id,
      record?.dataset_id,
      isForkProfile,
      setForkDocumentParser,
      setDocumentPipelineParser,
      hideChangeParserModal,
    ],
  );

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
  };
};

export type UseChangeDocumentParserShowType = Pick<
  ReturnType<typeof useChangeDocumentParser>,
  'showChangeParserModal'
>;
