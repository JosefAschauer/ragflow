import { ConfirmDeleteDialog } from '@/components/confirm-delete-dialog';
import { DocumentPipelineDialog } from '@/components/document-pipeline-dialog';
import { useFetchKnowledgeBaseConfiguration } from '@/hooks/use-knowledge-request';
import { ModelResourceAccessUserIdContext } from '@/hooks/use-llm-request';
import { IDocumentInfo } from '@/interfaces/database/document';
import { IChangeParserRequestBody } from '@/interfaces/request/document';
import { getExtension } from '@/utils/document-util';
import { ChunkMethodDialog } from './fork-profile/chunk-method-dialog';
import { useTranslation } from 'react-i18next';
import { isDocumentProcessing } from './utils';

type ChangeParserDialogProps = {
  record: IDocumentInfo;
  visible?: boolean;
  onOk: (values: IChangeParserRequestBody) => Promise<void>;
  hideModal: () => void;
  loading: boolean;
  readOnly?: boolean;
};

// The document parser-change dialog: the fork chunk-method dialog on a
// fork-profile dataset, else the pipeline-shaped parser config.
export function ChangeParserDialog({
  record,
  visible = true,
  onOk,
  hideModal,
  loading,
  readOnly = false,
}: ChangeParserDialogProps) {
  const { data: knowledgeDetails } = useFetchKnowledgeBaseConfiguration();
  const documentOwnerUserId = record.user_id || null;

  if (knowledgeDetails?.fork_profile) {
    return (
      <ModelResourceAccessUserIdContext.Provider value={documentOwnerUserId}>
        <ChunkMethodDialog
          documentId={record.id}
          parserId={record.chunk_method}
          parserConfig={record.parser_config}
          documentExtension={getExtension(record.name)}
          onOk={onOk}
          visible={visible}
          hideModal={hideModal}
          loading={loading}
        ></ChunkMethodDialog>
      </ModelResourceAccessUserIdContext.Provider>
    );
  }

  return (
    <ModelResourceAccessUserIdContext.Provider value={documentOwnerUserId}>
      <DocumentPipelineDialog
        parserId={record.chunk_method}
        pipelineId={record.pipeline_id}
        pipelineVersionId={record.pipeline_version_id}
        parserConfig={record.parser_config}
        onOk={onOk}
        hideModal={hideModal}
        loading={loading}
        saveDisabled={isDocumentProcessing(record)}
        readOnly={readOnly}
      ></DocumentPipelineDialog>
    </ModelResourceAccessUserIdContext.Provider>
  );
}

// Shown after a parser-config save when the document already has chunks:
// confirm dropping them and re-parsing with the saved settings.
export function ReparseConfirmDialog({
  visible,
  onOk,
  onCancel,
}: {
  visible: boolean;
  onOk: () => void | Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  return (
    <ConfirmDeleteDialog
      open={visible}
      title={t('knowledgeDetails.parseFile')}
      content={{ title: t('knowledgeDetails.parserConfigReparseTip') }}
      okButtonText={t('common.yes')}
      cancelButtonText={t('common.no')}
      onOk={onOk}
      onCancel={onCancel}
    ></ConfirmDeleteDialog>
  );
}
