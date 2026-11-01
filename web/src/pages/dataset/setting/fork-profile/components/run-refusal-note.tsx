import { useTranslation } from 'react-i18next';
import { RunRefusalCode } from '../run-refusals';

const RunRefusalMessageKeys: Record<RunRefusalCode, string> = {
  parser: 'knowledgeConfiguration.forkRunRefusalParser',
  raptor: 'knowledgeConfiguration.forkRunRefusalRaptor',
  artifact_heading_prefix:
    'knowledgeConfiguration.forkRunRefusalArtifactHeadingPrefix',
  visual_graph: 'knowledgeConfiguration.forkRunRefusalVisualGraph',
  llm_extras: 'knowledgeConfiguration.forkRunRefusalLlmExtras',
  parent_chunks: 'knowledgeConfiguration.forkRunRefusalParentChunks',
};

/** The lab parse run's refusal of a setting, shown under its control. */
export function RunRefusalNote({
  code,
  shown,
}: {
  code: RunRefusalCode;
  shown: boolean;
}) {
  const { t } = useTranslation();
  if (!shown) return null;
  return (
    <p
      className="text-xs text-state-warning"
      data-testid={`ds-settings-run-refusal-${code}`}
    >
      {t(RunRefusalMessageKeys[code])}
    </p>
  );
}

/** A fork control the lab has no route for (slice C), named in the UI. */
export function UnavailableNote({ messageKey }: { messageKey: string }) {
  const { t } = useTranslation();
  return <p className="text-xs text-text-secondary">{t(messageKey)}</p>;
}
