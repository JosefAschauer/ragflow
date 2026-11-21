import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import { useSymbolMaps } from '@/pages/dataset/setting/fork-profile/components/use-symbol-maps';
import { LucidePlay, LucideRefreshCw } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';
import { CoverageRow, useCorpusCoverage } from './use-corpus-coverage';

type Tone = 'absent' | 'weak' | 'covered' | 'unprobed';

const Dot: Record<Tone, string> = {
  absent: 'bg-state-error',
  weak: 'bg-state-warning',
  covered: 'bg-state-success',
  unprobed: 'bg-text-secondary',
};

function rowBranches(row: CoverageRow) {
  const list = row.branches?.length
    ? row.branches
    : row.branch
      ? [row.branch]
      : [];
  return list.join(', ') || '—';
}

function Bucket({
  title,
  hint,
  rows,
  tone,
  showRank,
  showFailed,
}: {
  title: string;
  hint: string;
  rows: CoverageRow[];
  tone: Tone;
  showRank?: boolean;
  showFailed?: boolean;
}) {
  const { t } = useTranslation();
  const columns = 2 + (showRank ? 3 : 0) + (showFailed ? 1 : 0);
  return (
    <section className="mb-6" data-bucket={tone}>
      <div className="flex items-center gap-2 mb-1">
        <span className={cn('inline-block size-2.5 rounded-full', Dot[tone])} />
        <h3 className="text-sm font-semibold text-text-primary">
          {title}{' '}
          <span className="text-text-secondary font-normal">
            ({rows.length})
          </span>
        </h3>
      </div>
      <p className="text-xs text-text-secondary mb-2">{hint}</p>
      <div className="border border-border-normal rounded-lg overflow-hidden">
        <table className="w-full text-xs">
          <thead className="bg-bg-card text-text-secondary">
            <tr>
              <th className="text-left px-3 py-1.5 font-medium">
                {t('knowledgeDetails.corpusGapsPage.concept')}
              </th>
              <th className="text-left px-3 py-1.5 font-medium">
                {t('knowledgeDetails.corpusGapsPage.probeQuery')}
              </th>
              {showRank ? (
                <>
                  <th className="text-right px-3 py-1.5 font-medium">
                    {t('knowledgeDetails.corpusGapsPage.rank')}
                  </th>
                  <th className="text-left px-3 py-1.5 font-medium">
                    {t('knowledgeDetails.corpusGapsPage.matched')}
                  </th>
                  <th className="text-left px-3 py-1.5 font-medium">
                    {t('knowledgeDetails.corpusGapsPage.branches')}
                  </th>
                </>
              ) : null}
              {showFailed ? (
                <th className="text-right px-3 py-1.5 font-medium">
                  {t('knowledgeDetails.corpusGapsPage.failedQueries')}
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td className="px-3 py-2 text-text-secondary" colSpan={columns}>
                  —
                </td>
              </tr>
            ) : (
              rows.map((r) => (
                <tr
                  key={r.concept}
                  className="border-t border-border-normal"
                  data-concept={r.concept}
                >
                  <td className="px-3 py-1.5 text-text-primary">{r.concept}</td>
                  <td className="px-3 py-1.5 text-text-secondary">{r.query}</td>
                  {showRank ? (
                    <>
                      <td className="px-3 py-1.5 text-right tabular-nums">
                        {r.best_rank || '—'}
                      </td>
                      <td className="px-3 py-1.5 text-text-secondary">
                        {r.matched}
                      </td>
                      <td className="px-3 py-1.5 text-text-secondary">
                        {rowBranches(r)}
                      </td>
                    </>
                  ) : null}
                  {showFailed ? (
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {r.failed_queries ?? 0}
                    </td>
                  ) : null}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default function CorpusGaps() {
  const { id = '' } = useParams();
  const { t } = useTranslation();
  const [selectedMap, setSelectedMap] = useState('');
  const { symbolMaps } = useSymbolMaps();
  // One polling observer per key: Auto is always read for its label, and
  // polls only while it is on display.
  const auto = useCorpusCoverage(id, '', { poll: selectedMap === '' });
  const named = useCorpusCoverage(id, selectedMap, {
    enabled: selectedMap !== '',
  });
  const { data, isLoading, run, starting } = selectedMap ? named : auto;
  const autoMap = auto.data?.symbol_map;
  const autoError = selectedMap ? undefined : data?.auto_error;

  const selectMap = (map: string) => {
    setSelectedMap(map);
    // Auto does not poll while a named map is shown, so a run started
    // elsewhere meanwhile is read on the way back.
    if (map === '') auto.refetch();
  };

  const status = data?.status ?? 'none';
  const running = status === 'running' || starting;
  const summary = data?.summary;
  const buckets = data?.buckets;
  const failedQueries = data?.failed_queries ?? 0;

  return (
    <Card as="article" className="relative me-5 mb-5 p-6 overflow-auto">
      <header className="mb-4">
        <h2 className="text-lg font-semibold text-text-primary">
          {t('knowledgeDetails.corpusGaps')}
        </h2>
        <p className="text-sm text-text-secondary mt-1 max-w-3xl">
          {t('knowledgeDetails.corpusGapsTip')}
        </p>
      </header>

      <div className="flex items-center gap-3 mb-6">
        <select
          className="h-9 rounded-md border border-border-normal bg-bg-card px-2 text-sm text-text-primary"
          value={selectedMap}
          disabled={running}
          onChange={(e) => selectMap(e.target.value)}
          aria-label={t('knowledgeDetails.corpusGapsPage.symbolMap')}
        >
          <option value="">
            {autoMap
              ? t('knowledgeDetails.corpusGapsPage.autoNamed', {
                  map: autoMap,
                })
              : t('knowledgeDetails.corpusGapsPage.autoDataset')}
          </option>
          {symbolMaps.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
        <Button disabled={running || isLoading} onClick={() => run()}>
          {status === 'done' ? <LucideRefreshCw /> : <LucidePlay />}
          {running
            ? t('knowledgeDetails.corpusGapsPage.probing', {
                done: data?.done ?? 0,
                total: data?.total ?? '?',
              })
            : status === 'done'
              ? t('knowledgeDetails.corpusGapsPage.rerun')
              : t('knowledgeDetails.corpusGapsPage.runProbe')}
        </Button>
        {summary ? (
          <span
            className="text-sm text-text-secondary ml-2"
            data-testid="corpus-gaps-summary"
          >
            {t('knowledgeDetails.corpusGapsPage.summary', {
              covered: summary.covered,
              weak: summary.weak,
              absent: summary.absent,
              unprobed: summary.unprobed ?? 0,
            })}
            {failedQueries > 0
              ? t('knowledgeDetails.corpusGapsPage.summaryFailed', {
                  count: failedQueries,
                })
              : null}
          </span>
        ) : null}
      </div>

      {status === 'error' ? (
        <div className="text-state-error text-sm mb-4">⚠ {data?.error}</div>
      ) : null}

      {buckets ? (
        <>
          <Bucket
            title={t('knowledgeDetails.corpusGapsPage.absentTitle')}
            hint={t('knowledgeDetails.corpusGapsPage.absentHint')}
            rows={buckets.absent ?? []}
            tone="absent"
          />
          <Bucket
            title={t('knowledgeDetails.corpusGapsPage.weakTitle')}
            hint={t('knowledgeDetails.corpusGapsPage.weakHint')}
            rows={buckets.weak ?? []}
            tone="weak"
            showRank
          />
          <Bucket
            title={t('knowledgeDetails.corpusGapsPage.coveredTitle')}
            hint={t('knowledgeDetails.corpusGapsPage.coveredHint')}
            rows={buckets.covered ?? []}
            tone="covered"
            showRank
            showFailed
          />
          <Bucket
            title={t('knowledgeDetails.corpusGapsPage.unprobedTitle')}
            hint={t('knowledgeDetails.corpusGapsPage.unprobedHint')}
            rows={buckets.unprobed ?? []}
            tone="unprobed"
            showRank
            showFailed
          />
        </>
      ) : autoError ? (
        <div
          className="text-sm text-text-secondary"
          data-testid="corpus-gaps-auto-error"
        >
          {autoError}
        </div>
      ) : status !== 'running' ? (
        <div className="text-sm text-text-secondary">
          {t('knowledgeDetails.corpusGapsPage.emptyState')}
        </div>
      ) : null}
    </Card>
  );
}
