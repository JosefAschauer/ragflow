import { SkeletonCard } from '@/components/skeleton-card';
import { Button } from '@/components/ui/button';
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { useFetchAgent } from '@/hooks/use-agent-request';
import { IModalProps } from '@/interfaces/common';
import { cn } from '@/lib/utils';
import { pipelinePreviewResultUrl } from '@/pages/dataflow-result/pipeline-preview-result-lab';
import { ArrowUpRight, Logs, SquareArrowOutUpRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useNavigate, useParams } from 'react-router';
import 'react18-json-view/src/style.css';
import {
  isEndOutputEmpty,
  useDownloadOutput,
} from '../hooks/use-download-output';
import { UseFetchLogReturnType } from '../hooks/use-fetch-pipeline-log';
import { DataflowTimeline } from './dataflow-timeline';

type LogSheetProps = IModalProps<any> & {
  uploadedFileData?: Record<string, any>;
} & Pick<
    UseFetchLogReturnType,
    'isCompleted' | 'isLogEmpty' | 'logs' | 'messageId'
  >;

export function PipelineLogSheet({
  hideModal,
  logs,
  isCompleted,
  isLogEmpty,
  messageId,
  uploadedFileData,
}: LogSheetProps) {
  const { t } = useTranslation();
  const { id } = useParams();
  const { data: agent } = useFetchAgent();
  const navigate = useNavigate();

  const { handleDownloadJson } = useDownloadOutput(logs);

  return (
    <Sheet open onOpenChange={hideModal} modal={false}>
      <SheetContent
        className={cn('top-20 h-auto flex flex-col p-0 gap-0')}
        onInteractOutside={(e) => e.preventDefault()}
      >
        <SheetHeader className="p-5">
          <SheetTitle className="flex items-center gap-2.5">
            <Logs className="size-4" /> {t('flow.log')}
            {isCompleted && (
              <Button
                variant={'ghost'}
                onClick={() =>
                  navigate(
                    pipelinePreviewResultUrl({
                      messageId,
                      agentId: id || '',
                      documentId: uploadedFileData?.id,
                      agentTitle: agent?.title,
                      createdBy: uploadedFileData?.created_by,
                      documentExtension: uploadedFileData?.extension,
                      documentName: uploadedFileData?.name,
                      documentSize: uploadedFileData?.size,
                      documentCreatedAt: uploadedFileData?.created_at,
                    }),
                  )
                }
              >
                {t('flow.viewResult')} <ArrowUpRight />
              </Button>
            )}
          </SheetTitle>
        </SheetHeader>
        <section className="flex-1 overflow-auto px-5 pt-5">
          {isLogEmpty ? (
            <SkeletonCard className="mt-2" />
          ) : (
            <DataflowTimeline traceList={logs}></DataflowTimeline>
          )}
        </section>
        <div className="px-5 pb-5">
          <Button
            onClick={handleDownloadJson}
            disabled={isEndOutputEmpty(logs)}
            className="w-full mt-8 bg-accent-primary-5 text-text-secondary hover:bg-accent-primary-5  hover:text-accent-primary hover:border-accent-primary hover:border"
          >
            <SquareArrowOutUpRight />
            {t('flow.exportJson')}
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
