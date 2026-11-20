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
}

export const CorpusCoverageKeys = {
  coverage: (datasetId: string, symbolMap: string) =>
    ['corpusCoverage', datasetId, symbolMap] as const,
};

export const CoveragePollMs = 3000;

/**
 * The caller's coverage run of one dataset: `symbolMap` empty reads the
 * newest run and starts with the dataset's own map. Polls while running.
 */
export function useCorpusCoverage(datasetId: string, symbolMap = '') {
  const queryClient = useQueryClient();

  const query = useQuery<CoverageResult>({
    queryKey: CorpusCoverageKeys.coverage(datasetId, symbolMap),
    enabled: Boolean(datasetId),
    refetchInterval: (q) =>
      (q.state.data as CoverageResult | undefined)?.status === 'running'
        ? CoveragePollMs
        : false,
    queryFn: async () => {
      const { data } = await getCorpusCoverage(datasetId, symbolMap);
      return (data?.data ?? { status: 'none' }) as CoverageResult;
    },
  });

  const { mutateAsync: start, isPending: starting } = useMutation({
    mutationKey: ['startCorpusCoverage', datasetId, symbolMap],
    mutationFn: async () => {
      const { data } = await startCorpusCoverage(datasetId, symbolMap);
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: CorpusCoverageKeys.coverage(datasetId, symbolMap),
      });
    },
  });

  const run = useCallback(() => start(), [start]);

  return { ...query, run, starting };
}
