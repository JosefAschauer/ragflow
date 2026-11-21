import { RAGFlowTooltip } from '@/components/ui/tooltip';
import { IDocumentInfo } from '@/interfaces/database/document';
import { cn } from '@/lib/utils';
import { useTranslation } from 'react-i18next';

export type ArtifactGroupingStamp = 'hidden' | 'done' | 'not_run';

/**
 * The list answers artifact_enrichment_version on fork-profile datasets only:
 * a missing key hides the mark, null or blank means grouping has not run, a
 * version means it is done.
 */
export function artifactGroupingStamp(
  version: string | null | undefined,
): ArtifactGroupingStamp {
  if (version === undefined) {
    return 'hidden';
  }
  if (typeof version === 'string' && version.trim()) {
    return 'done';
  }
  return 'not_run';
}

export function ArtifactGroupingMark({ record }: { record: IDocumentInfo }) {
  const { t } = useTranslation();
  const stamp = artifactGroupingStamp(record.artifact_enrichment_version);
  if (stamp === 'hidden') {
    return null;
  }
  const done = stamp === 'done';
  const label = done
    ? t('knowledgeDetails.artifactGroupingDone')
    : t('knowledgeDetails.artifactGroupingNotRun');
  const tip = done
    ? t('knowledgeDetails.artifactGroupingVersion', {
        version: record.artifact_enrichment_version,
      })
    : t('knowledgeDetails.artifactGroupingNotRunTip');
  return (
    <RAGFlowTooltip asChild tooltip={<p>{tip}</p>}>
      <span
        data-testid="ds-file-artifact-grouping-status"
        data-state={stamp}
        className={cn(
          'text-xs whitespace-nowrap',
          done ? 'text-text-secondary' : 'text-text-disabled',
        )}
      >
        {label}
      </span>
    </RAGFlowTooltip>
  );
}
