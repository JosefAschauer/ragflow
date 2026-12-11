import { AgentCategory, AgentQuery } from '@/constants/agent';
import { Images } from '@/constants/common';
import { useFetchMessageTrace } from '@/hooks/use-agent-request';
import { IKnowledgeFile } from '@/interfaces/database/dataset';
import { Routes } from '@/routes';
import api from '@/utils/api';
import { ReactNode, useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router';
import { IPipelineFileLogDetail } from './interface';
import { PipelineResultView } from './view';

// Search params of the pipeline-preview result page. The preview log sheet
// writes them (pipelinePreviewResultUrl) and this page reads them back.
export const PipelinePreviewSearchParams = {
  MessageId: 'id',
  AgentId: 'agent_id',
  AgentTitle: 'agent_title',
  DocumentId: 'doc_id',
  IsReadOnly: 'is_read_only',
  Type: 'type',
  CreatedBy: 'created_by',
  DocumentExtension: 'extension',
  DocumentName: 'doc_name',
  DocumentSize: 'doc_size',
  DocumentCreatedAt: 'doc_created_at',
} as const;

export type PipelinePreviewResultParams = {
  messageId: string;
  agentId: string;
  agentTitle?: string;
  documentId?: string;
  createdBy?: string;
  documentExtension?: string;
  documentName?: string;
  documentSize?: string | number;
  documentCreatedAt?: string | number;
};

// pipelinePreviewResultUrl builds the result-page URL of a finished preview
// run. Values are URI-encoded (file names may carry `&`, `=` or `#`); empty
// values are left out.
export function pipelinePreviewResultUrl(p: PipelinePreviewResultParams) {
  const entries: Array<[string, string | number | undefined]> = [
    [PipelinePreviewSearchParams.MessageId, p.messageId],
    [PipelinePreviewSearchParams.AgentId, p.agentId],
    [PipelinePreviewSearchParams.DocumentId, p.documentId],
    [PipelinePreviewSearchParams.AgentTitle, p.agentTitle],
    [PipelinePreviewSearchParams.IsReadOnly, 'true'],
    [PipelinePreviewSearchParams.Type, 'dataflow'],
    [PipelinePreviewSearchParams.CreatedBy, p.createdBy],
    [PipelinePreviewSearchParams.DocumentExtension, p.documentExtension],
    [PipelinePreviewSearchParams.DocumentName, p.documentName],
    [PipelinePreviewSearchParams.DocumentSize, p.documentSize],
    [PipelinePreviewSearchParams.DocumentCreatedAt, p.documentCreatedAt],
  ];
  const query = entries
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`)
    .join('&');
  return `${Routes.DataflowResult}?${query}`;
}

export function readPipelinePreviewSearchParams(
  params: URLSearchParams,
): PipelinePreviewResultParams & { isReadOnly: boolean } {
  const get = (k: string) => params.get(k) || '';
  return {
    messageId: get(PipelinePreviewSearchParams.MessageId),
    agentId: get(PipelinePreviewSearchParams.AgentId),
    agentTitle: get(PipelinePreviewSearchParams.AgentTitle),
    documentId: get(PipelinePreviewSearchParams.DocumentId),
    createdBy: get(PipelinePreviewSearchParams.CreatedBy),
    documentExtension: get(PipelinePreviewSearchParams.DocumentExtension),
    documentName: get(PipelinePreviewSearchParams.DocumentName),
    documentSize: get(PipelinePreviewSearchParams.DocumentSize),
    documentCreatedAt: get(PipelinePreviewSearchParams.DocumentCreatedAt),
    isReadOnly: get(PipelinePreviewSearchParams.IsReadOnly) === 'true',
  };
}

// useFetchPipelinePreviewResult reads the finished preview log and returns
// the END marker's first trace: the merged result DSL the view renders.
function useFetchPipelinePreviewResult(agentId: string, messageId: string) {
  const { data, setMessageId, setISStopFetchTrace } =
    useFetchMessageTrace(agentId);

  useEffect(() => {
    if (messageId) {
      setMessageId(messageId);
      setISStopFetchTrace(true);
    }
  }, [agentId, messageId, setISStopFetchTrace, setMessageId]);

  return useMemo(() => {
    if (Array.isArray(data)) {
      const latest = data?.at(-1);
      if (latest?.component_id === 'END' && Array.isArray(latest.trace)) {
        return latest.trace.at(0);
      }
    }
  }, [data]);
}

function AgentPreviewResult({
  params,
}: {
  params: ReturnType<typeof readPipelinePreviewSearchParams>;
}) {
  const pipelineResult = useFetchPipelinePreviewResult(
    params.agentId,
    params.messageId,
  );

  // The preview has no document row, so the document info comes from the
  // search params the preview log sheet passed.
  const documentInfo = useMemo<IKnowledgeFile>(
    () =>
      ({
        name: params.documentName,
        size: Number(params.documentSize) || 0,
        create_date: params.documentCreatedAt
          ? new Date(Number(params.documentCreatedAt) * 1000).toISOString()
          : '',
      }) as IKnowledgeFile,
    [params.documentCreatedAt, params.documentName, params.documentSize],
  );

  const fileType = useMemo(() => {
    const ext = params.documentExtension || '';
    return Images.some((x) => x === ext)
      ? params.documentName?.split('.').pop() || ext
      : ext;
  }, [params.documentExtension, params.documentName]);

  const fileUrl = `${api.downloadFile}?id=${params.documentId}&created_by=${params.createdBy}`;

  return (
    <PipelineResultView
      documentInfo={documentInfo}
      dataset={pipelineResult as IPipelineFileLogDetail}
      fileUrl={fileUrl}
      isReadOnly={params.isReadOnly}
      backTo={`${Routes.Agent}/${params.agentId}?${AgentQuery.Category}=${AgentCategory.DataflowCanvas}`}
      documentExtension={fileType}
    />
  );
}

// PipelinePreviewResult renders the result of a pipeline preview run when the
// page carries agent_id, and the dataset result (fallback) otherwise.
export function PipelinePreviewResult({ fallback }: { fallback: ReactNode }) {
  const [searchParams] = useSearchParams();
  const params = readPipelinePreviewSearchParams(searchParams);
  if (!params.agentId) {
    return <>{fallback}</>;
  }
  return <AgentPreviewResult params={params} />;
}
