import api from '@/utils/api';
import { registerNextServer } from '@/utils/register-server';

/** The two dataset kinds the create dialog offers. */
export type DatasetKind = 'fork' | 'upstream';

const methods = {
  createDataset: {
    url: api.createKb,
    method: 'post',
  },
} as const;

const forkDatasetService = registerNextServer<keyof typeof methods>(methods);

/**
 * POST /api/v1/datasets?dataset_kind=<kind>: the body is the chosen form's
 * values as they are; the kind travels in the query, never in the body.
 */
export const createDatasetOfKind = (
  body: Record<string, any>,
  kind: DatasetKind,
) =>
  forkDatasetService.createDataset(
    { data: body, params: { dataset_kind: kind } },
    true,
  );
