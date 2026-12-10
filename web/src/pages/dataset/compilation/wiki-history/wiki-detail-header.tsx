import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { IArtifact } from '@/interfaces/database/dataset';
import type { IWikiCommit } from '@/interfaces/database/wiki-history';
import { MoveLeft } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';

type WikiDetailHeaderProps = {
  title: string | undefined;
  displayedArtifact: IArtifact | null | undefined;
  commitDetail: IWikiCommit | null | undefined;
  isVersionView: boolean;
  loading: boolean;
  toolbar: ReactNode;
  canGoBack: boolean;
  previousEntryTitle: string | undefined;
  linkNavLoading: boolean;
  onBack: () => void;
};

export function WikiDetailHeader({
  title,
  displayedArtifact,
  commitDetail,
  isVersionView,
  loading,
  toolbar,
  canGoBack,
  previousEntryTitle,
  linkNavLoading,
  onBack,
}: WikiDetailHeaderProps) {
  const { t } = useTranslation();

  return (
    <header className="shrink-0 px-5 pt-2 pb-4">
      {canGoBack && (
        <div className="shrink-0 pt-2 pb-2">
          <Button
            variant="ghost"
            size="sm"
            onClick={onBack}
            disabled={linkNavLoading}
            className="p-0 bg-transparent hover:bg-transparent text-text-secondary"
          >
            <MoveLeft className="size-4 mr-1" />
            {previousEntryTitle ?? t('common.back')}
          </Button>
        </div>
      )}
      <div className="flex items-start justify-between gap-4">
        {loading ? (
          <Skeleton className="mt-1 h-9 w-2/3 max-w-md" />
        ) : (
          <div className="flex flex-col gap-2 min-w-0">
            <h1 className="text-3xl font-semibold text-text-primary break-words">
              {title ?? displayedArtifact?.title}
            </h1>
            <div className="flex items-center gap-2 min-w-0">
              {isVersionView && commitDetail && (
                <span
                  className="text-sm text-accent-primary bg-accent-primary-5 px-2 py-0.5 rounded truncate"
                  data-testid="wiki-version-badge"
                >
                  {commitDetail.title}
                </span>
              )}
            </div>
          </div>
        )}

        {loading ? <Skeleton className="size-8 shrink-0" /> : toolbar}
      </div>
    </header>
  );
}
