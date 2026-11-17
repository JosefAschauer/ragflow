import { ButtonLoading } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { InputForm as UpstreamDatasetCreatingForm } from '@/pages/datasets/dataset-creating-dialog';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  DatasetCreatingFormId,
  ForkDatasetCreatingForm,
} from './fork-dataset-creating-form';
import { DatasetKind } from './use-save-dataset-of-kind';

type DatasetKindCreatingDialogProps = {
  hideModal?(): void;
  loading?: boolean;
  onOk(data: Record<string, any>, kind: DatasetKind): Promise<any> | void;
};

const Kinds: { kind: DatasetKind; label: string }[] = [
  { kind: 'fork', label: 'knowledgeList.datasetKindFork' },
  { kind: 'upstream', label: 'knowledgeList.datasetKindUpstream' },
];

/**
 * The create dialog of the datasets page: the user picks the dataset kind,
 * then fills that kind's own form (the fork form, or upstream's form as
 * upstream ships it). The submit carries the chosen kind with the form's
 * values unchanged; the choice is the only switch.
 */
export function DatasetKindCreatingDialog({
  hideModal,
  onOk,
  loading,
}: DatasetKindCreatingDialogProps) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<DatasetKind>('fork');

  const submit = (data?: Record<string, any>) => onOk(data ?? {}, kind);

  return (
    <Dialog open onOpenChange={hideModal}>
      <DialogContent
        className="sm:max-w-[425px] focus-visible:!outline-none flex flex-col"
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            const form = document.getElementById(
              DatasetCreatingFormId,
            ) as HTMLFormElement;
            form?.requestSubmit();
          }
        }}
      >
        <DialogHeader>
          <DialogTitle>{t('knowledgeList.createKnowledgeBase')}</DialogTitle>
        </DialogHeader>
        <DialogDescription></DialogDescription>
        <RadioGroup
          aria-label={t('knowledgeList.datasetKind')}
          value={kind}
          onValueChange={(value) => setKind(value as DatasetKind)}
          className="flex flex-col gap-2"
        >
          {Kinds.map((x) => (
            <div key={x.kind} className="flex items-center gap-2">
              <RadioGroupItem
                value={x.kind}
                id={`dataset-kind-${x.kind}`}
                data-testid={`dataset-kind-${x.kind}`}
              />
              <Label htmlFor={`dataset-kind-${x.kind}`}>{t(x.label)}</Label>
            </div>
          ))}
        </RadioGroup>
        {kind === 'fork' ? (
          <ForkDatasetCreatingForm key="fork" onOk={submit} />
        ) : (
          <UpstreamDatasetCreatingForm key="upstream" onOk={submit} />
        )}
        <DialogFooter>
          <ButtonLoading
            type="submit"
            form={DatasetCreatingFormId}
            loading={loading}
          >
            {t('common.save')}
          </ButtonLoading>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
