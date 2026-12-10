import { ConfirmDeleteDialog } from '@/components/confirm-delete-dialog';
import message from '@/components/ui/message';
import { useApplyDatasetParserConfig } from '@/hooks/use-apply-dataset-parser-config';
import { useTranslation } from 'react-i18next';

type ApplyParserConfigDialogProps = {
  datasetId: string;
  // What the operator tabs started from, in the shape the configuration is
  // stored in. The applied diff is computed on write, so the values have to
  // travel with the request: without them a switch the form filled in as "off"
  // reads as one the user turned off.
  parserConfigDefaults?: Record<string, any>;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  // fork: a fork-profile dataset, whose apply keeps table-column and vision
  // settings and skips parsed files it would reset.
  variant?: 'upstream' | 'fork';
};

export function ApplyParserConfigDialog({
  datasetId,
  parserConfigDefaults,
  open,
  onOpenChange,
  variant = 'upstream',
}: ApplyParserConfigDialogProps) {
  const { t } = useTranslation();
  const { mutateAsync, isPending, error, reset } =
    useApplyDatasetParserConfig(datasetId);
  const fork = variant === 'fork';

  const handleCancel = () => {
    if (isPending) {
      return;
    }
    reset();
    onOpenChange(false);
  };

  const handleApply = async (event?: { preventDefault(): void }) => {
    // Yes is a Radix close action: keep the dialog open until the apply
    // succeeds, so a failure stays visible and Yes can retry.
    event?.preventDefault();
    if (isPending) {
      return;
    }
    try {
      const result = await mutateAsync(parserConfigDefaults);
      const skipped = result?.reparse_required_documents ?? 0;
      message.success(
        fork && skipped > 0
          ? t('knowledgeConfiguration.forkParserSettingsAppliedSkipped', {
              count: skipped,
            })
          : t('knowledgeConfiguration.parserSettingsApplied'),
      );
      onOpenChange(false);
    } catch {
      // Keep the dialog open so Yes can retry the operation.
    }
  };

  return (
    <ConfirmDeleteDialog
      open={open}
      title={t('knowledgeConfiguration.applyParserSettingsTitle')}
      content={{
        title: t(
          fork
            ? 'knowledgeConfiguration.forkParserSettingsChangeWarning'
            : 'knowledgeConfiguration.parserSettingsChangeWarning',
        ),
        node: error ? (
          <p role="alert" className="text-state-error text-sm">
            {t('knowledgeConfiguration.parserSettingsApplyFailed')}{' '}
            {error.message}
          </p>
        ) : null,
      }}
      okButtonText={t('common.yes')}
      cancelButtonText={t('common.no')}
      onOk={handleApply}
      onCancel={handleCancel}
      // Escape (and any other Radix close) counts as No.
      onOpenChange={(next) => {
        if (!next) {
          handleCancel();
        }
      }}
    ></ConfirmDeleteDialog>
  );
}
