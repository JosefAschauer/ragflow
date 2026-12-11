import { Button } from '@/components/ui/button';
import message from '@/components/ui/message';
import { useSetModalState } from '@/hooks/common-hooks';
import { CirclePlay } from 'lucide-react';
import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import { Operator } from './constant';
import { RunTooltip } from './flow-tooltip';
import { useFetchPipelineLog } from './hooks/use-fetch-pipeline-log';
import { useRunDataflow } from './hooks/use-run-dataflow';
import { PipelineLogSheet } from './pipeline-log-sheet';
import PipelineRunSheet from './pipeline-run-sheet';
import useGraphStore from './store';
import { debugRunLimitsTooltipKey } from './utils/debug-run-limits';

// LabPipelinePreview is the pipeline canvas's Run entry: it checks for a
// Tokenizer node, opens the run sheet (one upload), runs the preview through
// chat/completions and shows the preview log. It takes the props of the
// edition slot it fills.
export function PipelinePreview(_props: {
  readOnly?: boolean;
  title?: string;
}) {
  void _props;
  const { t } = useTranslation();

  const {
    visible: pipelineRunSheetVisible,
    hideModal: hidePipelineRunSheet,
    showModal: showPipelineRunSheet,
  } = useSetModalState();

  const {
    visible: pipelineLogSheetVisible,
    showModal: showPipelineLogSheet,
    hideModal: hidePipelineLogSheet,
  } = useSetModalState();

  const { isParsing, logs, messageId, setMessageId, isCompleted, isLogEmpty } =
    useFetchPipelineLog(pipelineLogSheetVisible);

  const findNodeByName = useGraphStore((state) => state.findNodeByName);

  const handleRunPipeline = useCallback(() => {
    if (!findNodeByName(Operator.Tokenizer)) {
      message.warning(t('flow.tokenizerRequired'));
      return;
    }

    if (isParsing) {
      showPipelineLogSheet();
    } else {
      hidePipelineLogSheet();
      showPipelineRunSheet();
    }
  }, [
    findNodeByName,
    hidePipelineLogSheet,
    isParsing,
    showPipelineLogSheet,
    showPipelineRunSheet,
    t,
  ]);

  const {
    run: runPipeline,
    loading: pipelineRunning,
    uploadedFileData,
  } = useRunDataflow({ showLogSheet: showPipelineLogSheet, setMessageId });

  const runTooltipKey = debugRunLimitsTooltipKey(true);
  const runButton = (
    <Button
      data-testid="agent-run"
      variant={'secondary'}
      onClick={handleRunPipeline}
    >
      <CirclePlay />
      {t('flow.run')}
    </Button>
  );

  return (
    <>
      {runTooltipKey ? (
        <RunTooltip tooltip={runTooltipKey}>{runButton}</RunTooltip>
      ) : (
        runButton
      )}
      {pipelineLogSheetVisible && (
        <PipelineLogSheet
          hideModal={hidePipelineLogSheet}
          isCompleted={isCompleted}
          isLogEmpty={isLogEmpty}
          logs={logs}
          messageId={messageId}
          uploadedFileData={uploadedFileData}
        ></PipelineLogSheet>
      )}
      {pipelineRunSheetVisible && (
        <PipelineRunSheet
          hideModal={hidePipelineRunSheet}
          run={runPipeline}
          loading={pipelineRunning}
        ></PipelineRunSheet>
      )}
    </>
  );
}
