import { DocumentPipelineDialog } from '@/components/document-pipeline-dialog';
import { useFetchKnowledgeBaseConfiguration } from '@/hooks/use-knowledge-request';
import { IDocumentInfo } from '@/interfaces/database/document';
import { IChangeParserRequestBody } from '@/interfaces/request/document';
import { getExtension } from '@/utils/document-util';
import { ChunkMethodDialog } from './fork-profile/chunk-method-dialog';

type ChangeParserDialogProps = {
  record: IDocumentInfo;
  visible?: boolean;
  onOk: (values: IChangeParserRequestBody) => Promise<void>;
  hideModal: () => void;
  loading: boolean;
};

// The document parser-change dialog: the fork chunk-method dialog on a
// fork-profile dataset, else the pipeline-shaped parser config.
export function ChangeParserDialog({
  record,
  visible = true,
  onOk,
  hideModal,
  loading,
}: ChangeParserDialogProps) {
  const { data: knowledgeDetails } = useFetchKnowledgeBaseConfiguration();

  if (knowledgeDetails?.fork_profile) {
    return (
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
    );
  }

  return (
    <DocumentPipelineDialog
      parserId={record.chunk_method}
      pipelineId={record.pipeline_id}
      parserConfig={record.parser_config}
      onOk={onOk}
      hideModal={hideModal}
      loading={loading}
    ></DocumentPipelineDialog>
  );
}
