import { ButtonLoading } from '@/components/ui/button';
import { ParseType } from '@/constants/knowledge';
import { isEqual } from 'lodash';
import { useState } from 'react';
import { useFormContext } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';
import { ApplyParserConfigDialog } from '../apply-parser-config-dialog';
import { buildDatasetUpdateRequestBody } from './request-body';
import { useUpdateForkKnowledge } from './use-update-fork-knowledge';

/**
 * The update body of a validated form submit: the fork's save transform
 * (read-only diagnostics dropped, the unused mode's field cleared) through
 * buildDatasetUpdateRequestBody.
 */
export function forkSettingsSaveBody(originalValues: Record<string, any>) {
  const values = { ...originalValues };
  // Dataset GET diagnostics are read-only top-level data. Keep this guard
  // even though the form schema does not register the field.
  delete values['graphrag_effective_limits'];
  if (values.parse_type === ParseType.BuiltIn) {
    values.pipeline_id = null;
  } else {
    values.chunk_method = null;
  }
  delete values['parseType'];
  return buildDatasetUpdateRequestBody(values);
}

/**
 * Whether a save changes the dataset's chunk method or parser config: both
 * sides go through the save transform, so only a change that reaches the
 * request body counts.
 */
export function forkParserSettingsChanged(
  saved: Record<string, any> | undefined,
  submitted: Record<string, any>,
) {
  if (!saved) {
    return false;
  }
  const [before, after] = [saved, submitted].map(forkSettingsSaveBody);
  return (
    (before.chunk_method || '') !== (after.chunk_method || '') ||
    !isEqual(before.parser_config, after.parser_config)
  );
}

export function SavingButton({ documentCount }: { documentCount?: number }) {
  const { saveKnowledgeConfiguration, loading: submitLoading } =
    useUpdateForkKnowledge();
  const form = useFormContext();
  const { id: kb_id } = useParams();
  const { t } = useTranslation();
  const [applyOpen, setApplyOpen] = useState(false);

  return (
    <>
      <ButtonLoading
        loading={submitLoading}
        data-testid="ds-settings-page-save-btn"
        type="button"
        onClick={() => {
          void form.handleSubmit(async (values) => {
            const changed = forkParserSettingsChanged(
              form.formState?.defaultValues,
              values,
            );
            const result = await saveKnowledgeConfiguration({
              kb_id,
              ...forkSettingsSaveBody(values),
            });
            if (result?.code === 0 && changed && (documentCount ?? 0) > 0) {
              setApplyOpen(true);
            }
          })();
        }}
      >
        {t('knowledgeConfiguration.save')}
      </ButtonLoading>
      {kb_id && (
        <ApplyParserConfigDialog
          datasetId={kb_id}
          open={applyOpen}
          onOpenChange={setApplyOpen}
          variant="fork"
        />
      )}
    </>
  );
}
