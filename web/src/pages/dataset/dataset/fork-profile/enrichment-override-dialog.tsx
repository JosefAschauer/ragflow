import { RAGFlowSelect } from '@/components/ragflow-select';
import { ButtonLoading } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { useFetchKnowledgeBaseConfiguration } from '@/hooks/use-knowledge-request';
import { IDocumentInfo } from '@/interfaces/database/document';
import { RunRefusalNote } from '@/pages/dataset/setting/fork-profile/components/run-refusal-note';
import { refusesArtifactHeadingPrefix } from '@/pages/dataset/setting/fork-profile/run-refusals';
import { useCallback, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { EnrichmentOverrideSubmit } from './use-enrichment-override';

// Tri-state per-document override for the enrichment enable / heading-prefix
// toggles: a document may inherit the dataset, or explicitly opt in / out.
// "inherit" is sent as a reset (the backend deletes the key); on/off are
// stored explicitly. The grouping VLM is a dataset setting only: there is no
// per-document picker, and every save resets any stale per-document copy of
// `artifact_enrichment_vlm_model`.
const INHERIT = 'inherit';
const ON = 'on';
const OFF = 'off';

type ToggleState = typeof INHERIT | typeof ON | typeof OFF;

function toggleFrom(value: boolean | undefined): ToggleState {
  if (value === true) return ON;
  if (value === false) return OFF;
  return INHERIT;
}

type EnrichmentOverrideDialogProps = {
  record: IDocumentInfo;
  loading: boolean;
  hideModal: () => void;
  onOk: (values: EnrichmentOverrideSubmit) => Promise<void>;
};

export function EnrichmentOverrideDialog({
  record,
  loading,
  hideModal,
  onOk,
}: EnrichmentOverrideDialogProps) {
  const { t } = useTranslation();
  const { data: knowledgeDetails } = useFetchKnowledgeBaseConfiguration();
  const pc = record.parser_config || {};

  const [enabled, setEnabled] = useState<ToggleState>(
    toggleFrom(pc.artifact_enrichment_enabled),
  );
  const [heading, setHeading] = useState<ToggleState>(
    toggleFrom(pc.artifact_heading_prefix_enabled),
  );

  const toggleOptions = useMemo(
    () => [
      { label: t('knowledgeConfiguration.enrichmentInherit'), value: INHERIT },
      { label: t('knowledgeConfiguration.enrichmentEnabled'), value: ON },
      { label: t('knowledgeConfiguration.enrichmentDisabled'), value: OFF },
    ],
    [t],
  );

  // The document's effective state of each toggle, as the fork decides it: a
  // document Off wins, else a dataset value set, else the document's own
  // override. The parse run refuses the heading prefix while enrichment is on.
  const datasetConfig = knowledgeDetails?.fork_parser_config;
  const effective = (state: ToggleState, datasetValue: unknown) => {
    if (state === OFF) {
      return false;
    }
    if (datasetValue !== undefined && datasetValue !== null) {
      return !!datasetValue;
    }
    return state === ON;
  };
  const headingPrefixRefused = refusesArtifactHeadingPrefix(
    effective(enabled, datasetConfig?.artifact_enrichment_enabled),
    effective(heading, datasetConfig?.artifact_heading_prefix_enabled),
  );

  const handleSave = useCallback(() => {
    const parserConfig: EnrichmentOverrideSubmit['parserConfig'] = {};
    const resetKeys: string[] = [];

    const applyToggle = (state: ToggleState, key: string) => {
      if (state === ON) {
        parserConfig[key] = true;
      } else if (state === OFF) {
        parserConfig[key] = false;
      } else {
        resetKeys.push(key);
      }
    };
    applyToggle(enabled, 'artifact_enrichment_enabled');
    applyToggle(heading, 'artifact_heading_prefix_enabled');
    resetKeys.push('artifact_enrichment_vlm_model');
    onOk({ parserConfig, resetKeys });
  }, [enabled, heading, onOk]);

  return (
    <Dialog open onOpenChange={hideModal}>
      <DialogContent
        className="sm:max-w-[460px]"
        data-testid="enrichment-override-modal"
      >
        <DialogHeader>
          <DialogTitle>
            {t('knowledgeConfiguration.enrichmentOverrideTitle')}
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-4 py-2">
          <div className="space-y-1">
            <Label>{t('knowledgeConfiguration.artifactEnrichment')}</Label>
            <RAGFlowSelect
              value={enabled}
              onChange={(value) => setEnabled(value as ToggleState)}
              options={toggleOptions}
            />
          </div>
          <div className="space-y-1">
            <Label>{t('knowledgeConfiguration.headingPrefix')}</Label>
            <RAGFlowSelect
              value={heading}
              onChange={(value) => setHeading(value as ToggleState)}
              options={toggleOptions}
            />
            <RunRefusalNote
              code="artifact_heading_prefix"
              shown={headingPrefixRefused}
            />
          </div>
        </div>
        <DialogFooter>
          <ButtonLoading
            data-testid="enrichment-override-save"
            onClick={handleSave}
            loading={loading}
          >
            {t('common.save')}
          </ButtonLoading>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
