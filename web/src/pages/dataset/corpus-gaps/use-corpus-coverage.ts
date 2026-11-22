import {
  getCorpusCoverage,
  startCorpusCoverage,
} from '@/services/knowledge-service';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';

// One concept's probe outcome (Go internal/forkeval/jobs/results.go).
export interface CoverageRow {
  concept: string;
  query: string;
  best_rank: number;
  matched: string;
  branch?: string;
  branches?: string[];
  // Absent on runs persisted before the unprobed bucket existed.
  failed_queries?: number;
}

export interface CoverageBuckets {
  absent: CoverageRow[];
  weak: CoverageRow[];
  covered: CoverageRow[];
  unprobed?: CoverageRow[];
}

// The R3 answer: the run's persisted fields, and on `done` its result.
export interface CoverageResult {
  status: 'none' | 'running' | 'done' | 'error';
  done?: number;
  total?: number;
  symbol_map?: string;
  // GetCoverage answers null for a field the run has not written yet.
  started_at?: number | null;
  finished_at?: number | null;
  error?: string;
  summary?: {
    absent: number;
    weak: number;
    covered: number;
    unprobed?: number;
  };
  branch_summary?: Record<string, number>;
  buckets?: CoverageBuckets;
  vocabulary_gaps?: Record<string, string[]>;
  failed_queries?: number;
  // A read without a map when Auto resolves no map: the server's reason.
  auto_error?: string;
  // False only while the answer is transient: the server's map list is not
  // ready yet, or its symbol-domain detection read failed.
  auto_ready?: boolean;
}

export const CorpusCoverageKeys = {
  dataset: (datasetId: string) => ['corpusCoverage', datasetId] as const,
  coverage: (datasetId: string, symbolMap: string) =>
    ['corpusCoverage', datasetId, symbolMap] as const,
};

export const CoveragePollMs = 3000;

// A failed read. Transient: a server exception (code 100), a failed fetch
// (request.ts errorHandler's code 1999) or an HTTP 5xx; any other failure,
// such as a 4xx, is permanent.
class CoverageReadError extends Error {
  constructor(
    message: string,
    readonly transient: boolean,
  ) {
    super(message);
  }
}

const isTransient = (error: unknown) =>
  error instanceof CoverageReadError && error.transient;

/**
 * The caller's coverage run of one dataset: `symbolMap` empty = the map Auto
 * resolves, for both the read and the start. With `poll`, it polls while the
 * run is running, Auto's answer is transient (`auto_ready` false), or the
 * last read failed transiently.
 */
export function useCorpusCoverage(
  datasetId: string,
  symbolMap = '',
  { enabled = true, poll = true }: { enabled?: boolean; poll?: boolean } = {},
) {
  const queryClient = useQueryClient();

  const query = useQuery<CoverageResult>({
    queryKey: CorpusCoverageKeys.coverage(datasetId, symbolMap),
    enabled: Boolean(datasetId) && enabled,
    // The request layer toasts each failed read and the poll already
    // retries, so a retry here only repeats the toast.
    retry: false,
    refetchInterval: (q) => {
      const data = q.state.data as CoverageResult | undefined;
      return poll &&
        (data?.status === 'running' ||
          data?.auto_ready === false ||
          (q.state.status === 'error' && isTransient(q.state.error)))
        ? CoveragePollMs
        : false;
    },
    // A refusal (code 102) is an answer: no run to show. Any other failure
    // throws, so the query keeps the last answer and, through it, the poll;
    // a transient one also polls with nothing cached.
    queryFn: async () => {
      // An HTTP error resolves as the bare Response (request.ts errorHandler).
      const res: any = await getCorpusCoverage(datasetId, symbolMap);
      const body = res?.data;
      if (body?.code === 0 || body?.code === 102) {
        return (body.data ?? { status: 'none' }) as CoverageResult;
      }
      const status: number | undefined = res?.response?.status ?? res?.status;
      throw new CoverageReadError(
        body?.message ?? `coverage read failed (${status ?? body?.code})`,
        body?.code === 100 || body?.code === 1999 || (status ?? 0) >= 500,
      );
    },
  });

  const { mutateAsync: start, isPending: starting } = useMutation({
    mutationKey: ['startCorpusCoverage', datasetId, symbolMap],
    mutationFn: async () => {
      const { data } = await startCorpusCoverage(datasetId, symbolMap);
      return data;
    },
    // A start of any map can change the run Auto resolves to, so every
    // coverage key of the dataset refetches.
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: CorpusCoverageKeys.dataset(datasetId),
      });
    },
  });

  const run = useCallback(() => start(), [start]);

  return { ...query, run, starting };
}
