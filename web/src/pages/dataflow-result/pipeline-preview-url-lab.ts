import { Routes } from '@/routes';

// URL and search-param helpers of the pipeline-preview result page. Kept free of
// the result view stack so the agent page's log sheet can import them cheaply.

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
