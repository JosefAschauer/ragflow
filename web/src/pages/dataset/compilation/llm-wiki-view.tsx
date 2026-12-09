import { GenerateType } from '@/constants/knowledge';
import {
  useGenerateStatus,
  useTraceRunData,
} from '@/hooks/use-dataset-generate';
import {
  useFetchArtifactTopicList,
  useFetchKnowledgeBaseConfiguration,
} from '@/hooks/use-knowledge-request';
import { IArtifact } from '@/interfaces/database/dataset';
import { useCallback, useState } from 'react';

import {
  CompilationViewLayout,
  CompilationViewProps,
} from './compilation-view-layout';
import { LeftPanelTab, ViewMode } from './constants';
import CompilationEmptyState from './empty-state';
import { useCompilationArtifact } from './hooks/use-compilation-artifact';
import { useRunEndEffect } from './hooks/use-run-end-effect';
import { CompilationLoadingCard } from './loading-card';
import { WikiLeftPanel } from './wiki-left-panel';
import { WikiHistoryDetailContent as WikiDetailContent } from './wiki-history/wiki-history-detail-content';

export function LlmWikiView(viewProps: CompilationViewProps) {
  const [leftTab, setLeftTab] = useState<LeftPanelTab>(LeftPanelTab.Contents);
  useFetchKnowledgeBaseConfiguration();
  const { topics, loading: topicListLoading } = useFetchArtifactTopicList();
  const { selectedArtifact, handleSelectArtifact, clearSelectedArtifact } =
    useCompilationArtifact();
  // Every left-panel select, a re-click of the open page included, returns
  // the page to its live view.
  const [leftPanelSelectCount, setLeftPanelSelectCount] = useState(0);
  const handleLeftPanelSelect = useCallback(
    (artifact: IArtifact) => {
      handleSelectArtifact(artifact);
      setLeftPanelSelectCount((count) => count + 1);
    },
    [handleSelectArtifact],
  );

  const { data: artifactRunData } = useTraceRunData(GenerateType.Artifact);
  const { status: artifactStatus } = useGenerateStatus(artifactRunData);

  useRunEndEffect(artifactStatus);

  const handleLeftTabChange = (value: string) => {
    setLeftTab(value as LeftPanelTab);
  };

  const isLoading = topicListLoading && topics.length === 0;
  const isEmpty = topics.length === 0 && !topicListLoading;

  if (isLoading) {
    return (
      <CompilationViewLayout {...viewProps}>
        <CompilationLoadingCard />
      </CompilationViewLayout>
    );
  }

  if (isEmpty) {
    return (
      <CompilationViewLayout {...viewProps}>
        <CompilationEmptyState type={ViewMode.LlmWiki} data={artifactRunData} />
      </CompilationViewLayout>
    );
  }

  return (
    <CompilationViewLayout
      {...viewProps}
      defaultLeftSize={25}
      showRightPanel={Boolean(selectedArtifact)}
      navigation={
        <WikiLeftPanel
          tab={leftTab}
          onTabChange={handleLeftTabChange}
          selectedArtifact={selectedArtifact}
          onSelectArtifact={handleLeftPanelSelect}
          onClearArtifact={clearSelectedArtifact}
        />
      }
    >
      {selectedArtifact && (
        <WikiDetailContent
          selectedArtifact={selectedArtifact}
          onSelectArtifact={handleSelectArtifact}
          leftPanelSelectCount={leftPanelSelectCount}
        />
      )}
    </CompilationViewLayout>
  );
}
