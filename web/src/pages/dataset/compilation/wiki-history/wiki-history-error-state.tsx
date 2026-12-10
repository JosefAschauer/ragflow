import { useTranslation } from 'react-i18next';

type WikiHistoryErrorStateProps = {
  error: Error | null;
};

/** A failed history read: the server's message, never an empty view. */
export function WikiHistoryErrorState({ error }: WikiHistoryErrorStateProps) {
  const { t } = useTranslation();

  return (
    <div
      role="alert"
      className="py-8 text-sm text-text-secondary break-words"
      data-testid="wiki-history-error"
    >
      {error?.message || t('message.requestError')}
    </div>
  );
}
