import { ButtonLoading } from '@/components/ui/button';
import { ParseType } from '@/constants/knowledge';
import { useUpdateKnowledge } from '@/hooks/use-knowledge-request';
import { useFormContext } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';
import { buildDatasetUpdateRequestBody } from './request-body';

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

export function SavingButton() {
  const { saveKnowledgeConfiguration, loading: submitLoading } =
    useUpdateKnowledge();
  const form = useFormContext();
  const { id: kb_id } = useParams();
  const { t } = useTranslation();

  return (
    <ButtonLoading
      loading={submitLoading}
      data-testid="ds-settings-page-save-btn"
      type="button"
      onClick={() => {
        void form.handleSubmit(async (values) => {
          await saveKnowledgeConfiguration({
            kb_id,
            ...forkSettingsSaveBody(values),
          });
        })();
      }}
    >
      {t('knowledgeConfiguration.save')}
    </ButtonLoading>
  );
}
