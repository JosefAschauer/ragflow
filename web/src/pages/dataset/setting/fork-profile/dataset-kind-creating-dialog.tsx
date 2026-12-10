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
import { DatasetKind } from '@/services/fork-dataset-service';
import { ChangeEvent, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  DatasetCreatingFormId,
  ForkDatasetCreatingForm,
} from './fork-dataset-creating-form';

type DatasetKindCreatingDialogProps = {
  hideModal?(): void;
  loading?: boolean;
  onOk(data: Record<string, any>, kind: DatasetKind): Promise<any> | void;
};

const Kinds: { kind: DatasetKind; label: string }[] = [
  { kind: 'fork', label: 'knowledgeList.datasetKindFork' },
  { kind: 'upstream', label: 'knowledgeList.datasetKindUpstream' },
];

// Writes a value into a react-hook-form text input the way typing does: the
// native value setter, then a bubbling input event React's onChange sees.
function typeInto(input: HTMLInputElement, value: string) {
  Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    'value',
  )!.set!.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

/**
 * The create dialog of the datasets page: the user picks the dataset kind,
 * then fills that kind's own form (the fork form, or upstream's form as
 * upstream ships it). The submit carries the chosen kind with the form's
 * values unchanged; the choice is the only switch. The name typed so far
 * survives a switch of the kind: the dialog keeps it as a draft and seeds
 * the newly mounted form with it (the fork form through initialValues;
 * upstream's form, which takes no initial values, through its name input).
 */
export function DatasetKindCreatingDialog({
  hideModal,
  onOk,
  loading,
}: DatasetKindCreatingDialogProps) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<DatasetKind>('fork');
  const nameDraft = useRef('');
  const formArea = useRef<HTMLDivElement>(null);

  const keepNameDraft = (e: ChangeEvent<HTMLDivElement>) => {
    const target = e.target as unknown as HTMLInputElement;
    if (target.name === 'name') {
      nameDraft.current = target.value;
    }
  };

  useEffect(() => {
    if (kind !== 'upstream' || !nameDraft.current) {
      return;
    }
    const input =
      formArea.current?.querySelector<HTMLInputElement>('input[name="name"]');
    if (input && input.value !== nameDraft.current) {
      typeInto(input, nameDraft.current);
    }
  }, [kind]);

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
        <div ref={formArea} onChange={keepNameDraft}>
          {kind === 'fork' ? (
            <ForkDatasetCreatingForm
              key="fork"
              onOk={submit}
              initialValues={{ name: nameDraft.current }}
            />
          ) : (
            <UpstreamDatasetCreatingForm
              key="upstream"
              onOk={submit}
              loading={loading}
            />
          )}
        </div>
        {/* Upstream's form renders its own footer with the Save button. */}
        {kind === 'fork' && (
          <DialogFooter>
            <ButtonLoading
              type="submit"
              form={DatasetCreatingFormId}
              loading={loading}
            >
              {t('common.save')}
            </ButtonLoading>
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
}
