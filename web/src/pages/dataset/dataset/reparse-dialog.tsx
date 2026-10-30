import { ConfirmDeleteDialog } from '@/components/confirm-delete-dialog';
import {
  DynamicForm,
  DynamicFormRef,
  FormFieldConfig,
  FormFieldType,
} from '@/components/dynamic-form';
import { Checkbox } from '@/components/ui/checkbox';
import { DocumentIngestOption } from '@/services/document-ingest-adapter';
import { DialogProps } from '@radix-ui/react-dialog';
import { memo, useCallback, useMemo, useRef } from 'react';
import { ControllerRenderProps } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

export const ReparseDialog = memo(
  ({
    handleOperationIconClick,
    enable_vision_rag,
    visible = true,
    hideModal,
  }: DialogProps & {
    handleOperationIconClick: (options?: DocumentIngestOption) => void;
    // The document's stored vision flag (the list answers the fork config).
    enable_vision_rag?: boolean;
    visible: boolean;
    hideModal: () => void;
  }) => {
    const { t } = useTranslation();

    // Existing chunks are always dropped on re-ingest; seed delete: true so
    // the click payload keeps the drop behavior. The vision checkbox starts
    // from the document's flag, checked when the document has none.
    const defaultValues = useMemo(
      () => ({
        delete: true,
        apply_kb: false,
        enable_vision_rag: enable_vision_rag ?? true,
      }),
      [enable_vision_rag],
    );

    const fields = useMemo<FormFieldConfig[]>(
      () => [
        {
          name: 'enable_vision_rag',
          label: '',
          type: FormFieldType.Checkbox,
          defaultValue: enable_vision_rag ?? true,
          render: (fieldProps: ControllerRenderProps) => (
            <div className="flex items-center text-text-secondary p-5 border border-border-button rounded-lg">
              <Checkbox
                {...fieldProps}
                checked={fieldProps.value}
                onCheckedChange={(checked: boolean) => {
                  fieldProps.onChange(checked);
                }}
                data-testid="reparse-vision-rag-checkbox"
              />
              <span className="ml-2">
                {t('knowledgeDetails.applyVisionRagSettings')}
              </span>
            </div>
          ),
        },
      ],
      [t, enable_vision_rag],
    );

    const formCallbackRef = useRef<DynamicFormRef>(null);

    const handleCancel = useCallback(() => {
      hideModal?.();
      formCallbackRef?.current?.reset();
    }, [formCallbackRef, hideModal]);

    const handleSave = useCallback(async () => {
      const instance = formCallbackRef?.current;
      if (!instance) {
        console.error('Form instance is null');
        return;
      }

      const check = await instance.trigger();
      if (check) {
        instance.submit();
        const formValues = instance.getValues();
        // Sent when the document has a stored flag or the box is unchecked;
        // an untouched default leaves the document's config alone.
        const visionOption =
          enable_vision_rag !== undefined ||
          formValues.enable_vision_rag === false
            ? { enable_vision_rag: formValues.enable_vision_rag }
            : {};
        handleOperationIconClick({
          delete: formValues.delete,
          apply_kb: formValues.apply_kb,
          ...visionOption,
        });
      }
    }, [formCallbackRef, handleOperationIconClick, enable_vision_rag]);

    return (
      <ConfirmDeleteDialog
        title={t(`knowledgeDetails.parseFile`)}
        onOk={() => handleSave()}
        onCancel={() => handleCancel()}
        open={visible}
        okButtonText={t('common.confirm')}
        content={{
          title: t(`knowledgeDetails.clearChunksReparseTip`),
          node: (
            <div>
              <DynamicForm.Root
                onSubmit={() => {}}
                ref={formCallbackRef}
                fields={fields}
                defaultValues={defaultValues}
              ></DynamicForm.Root>
            </div>
          ),
        }}
      ></ConfirmDeleteDialog>
    );
  },
);

ReparseDialog.displayName = 'ReparseDialog';
