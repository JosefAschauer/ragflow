export type DocumentIngestOption = {
  delete: boolean;
  apply_kb: boolean;
  // The reparse dialog's per-document vision toggle.
  enable_vision_rag?: boolean;
};

export type DocumentIngestPayload = {
  doc_ids: string[];
  run: number;
  delete?: boolean;
  apply_kb?: boolean;
  enable_vision_rag?: boolean;
};

export const buildDocumentIngestPayload = ({
  documentIds,
  run,
  option,
}: {
  documentIds: string[];
  run: number;
  option?: DocumentIngestOption;
}): DocumentIngestPayload => {
  const payload = {
    doc_ids: documentIds,
    run,
    ...(option || {}),
  };

  return run === 1 ? { ...payload, delete: true } : payload;
};
