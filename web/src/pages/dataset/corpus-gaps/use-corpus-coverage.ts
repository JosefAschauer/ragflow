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

/**
 * The caller's coverage run of one dataset: `symbolMap` empty = the map Auto
 * resolves, for both the read and the start. With `poll`, it polls while the
 * run is running or Auto's answer is transient (`auto_ready` false).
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
      return poll && (data?.status === 'running' || data?.auto_ready === false)
        ? CoveragePollMs
        : false;
    },
    // A refusal (code 102) is an answer: no run to show. Any other failure
    // (a server exception's code 100, a network error) is transient: it
    // throws, so the query keeps the last answer and, through it, the poll.
    queryFn: async () => {
      const { data } = await getCorpusCoverage(datasetId, symbolMap);
      if (data?.code !== 0 && data?.code !== 102) {
        throw new Error(data?.message ?? 'coverage read failed');
      }
      return (data?.data ?? { status: 'none' }) as CoverageResult;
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
