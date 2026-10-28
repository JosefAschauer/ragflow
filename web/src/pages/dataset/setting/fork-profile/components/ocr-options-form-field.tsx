import { RAGFlowFormItem } from '@/components/ragflow-form';
import { RAGFlowSelect } from '@/components/ragflow-select';
import { useFormContext, useWatch } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

export const OcrLanguageTags = [
  'en',
  'zh-Hans',
  'zh-Hant',
  'ru',
  'uk',
  'bg',
  'id',
  'es',
  'vi',
  'ja',
  'ko',
  'pt-BR',
  'de',
  'fr',
  'it',
  'el',
  'hi',
  'ar',
  'tr',
  'nl',
] as const;

const languageOptions = [
  { value: 'en', label: 'English' },
  { value: 'zh-Hans', label: 'Chinese (Simplified)' },
  { value: 'zh-Hant', label: 'Chinese (Traditional)' },
  { value: 'ru', label: 'Russian' },
  { value: 'uk', label: 'Ukrainian' },
  { value: 'bg', label: 'Bulgarian' },
  { value: 'id', label: 'Indonesian' },
  { value: 'es', label: 'Spanish' },
  { value: 'vi', label: 'Vietnamese' },
  { value: 'ja', label: 'Japanese' },
  { value: 'ko', label: 'Korean' },
  { value: 'pt-BR', label: 'Portuguese' },
  { value: 'de', label: 'German' },
  { value: 'fr', label: 'French' },
  { value: 'it', label: 'Italian' },
  { value: 'el', label: 'Greek' },
  { value: 'hi', label: 'Hindi' },
  { value: 'ar', label: 'Arabic' },
  { value: 'tr', label: 'Turkish' },
  { value: 'nl', label: 'Dutch' },
];

export function OcrOptionsFormField({
  namePrefix = 'parser_config.ocr',
  layoutName = 'parser_config.layout_recognize',
  allowInherit = false,
}: {
  namePrefix?: string;
  layoutName?: string;
  allowInherit?: boolean;
}) {
  const form = useFormContext();
  const { t } = useTranslation();
  const selectedParser = useWatch({
    control: form.control,
    name: layoutName,
  });
  const mode = useWatch({
    control: form.control,
    name: `${namePrefix}.mode`,
  });

  // Capability gate: only Docling currently consumes this contract. The
  // persisted shape is parser-neutral so another parser can opt in later
  // without changing dataset/document data.
  if (selectedParser !== 'Docling') {
    return null;
  }

  const modeOptions = [
    ...(allowInherit
      ? [
          {
            value: 'inherit',
            label: t(
              'knowledgeConfiguration.ocrModeInherit',
              'Use dataset setting',
            ),
          },
        ]
      : []),
    {
      value: 'auto',
      label: t('knowledgeConfiguration.ocrModeAuto', 'Automatic (fail closed)'),
    },
    {
      value: 'explicit',
      label: t('knowledgeConfiguration.ocrModeExplicit', 'Choose language'),
    },
  ];

  const scanPolicyOptions = [
    {
      value: 'auto',
      label: t('knowledgeConfiguration.ocrScanAuto', 'Automatic'),
    },
    {
      value: 'force',
      label: t('knowledgeConfiguration.ocrScanForce', 'Force full-page OCR'),
    },
    {
      value: 'never',
      label: t('knowledgeConfiguration.ocrScanNever', 'Do not run OCR'),
    },
  ];

  return (
    <div
      className="space-y-4 border-l-2 border-primary/30 pl-4 ml-2"
      data-testid="docling-ocr-options"
    >
      <div className="text-sm font-medium text-text-secondary">
        {t('knowledgeConfiguration.ocrOptions', 'OCR language')}
      </div>

      <RAGFlowFormItem
        name={`${namePrefix}.mode`}
        label={t('knowledgeConfiguration.ocrLanguageMode', 'Language mode')}
        tooltip={t(
          'knowledgeConfiguration.ocrLanguageModeTip',
          'Automatic mode detects the page script before OCR and stops for review when the result is ambiguous.',
        )}
        horizontal
      >
        {(field) => (
          <RAGFlowSelect
            value={field.value || (allowInherit ? 'inherit' : 'auto')}
            onChange={field.onChange}
            options={modeOptions}
            placeholder={t('common.selectPlaceholder', 'Select value')}
          />
        )}
      </RAGFlowFormItem>

      {mode === 'explicit' && (
        <RAGFlowFormItem
          name={`${namePrefix}.languages`}
          label={t('knowledgeConfiguration.ocrLanguage', 'OCR language')}
          tooltip={t(
            'knowledgeConfiguration.ocrLanguageTip',
            'Overrides automatic language detection for this dataset or document.',
          )}
          horizontal
        >
          {(field) => (
            <RAGFlowSelect
              value={field.value?.[0] || ''}
              onChange={(value: string) => field.onChange(value ? [value] : [])}
              options={languageOptions}
              placeholder={t('common.selectPlaceholder', 'Select value')}
            />
          )}
        </RAGFlowFormItem>
      )}

      {mode !== 'inherit' && (
        <RAGFlowFormItem
          name={`${namePrefix}.scan_policy`}
          label={t('knowledgeConfiguration.ocrScanPolicy', 'OCR policy')}
          tooltip={t(
            'knowledgeConfiguration.ocrScanPolicyTip',
            'Automatic OCRs scanned pages; force replaces an existing text layer; never disables OCR.',
          )}
          horizontal
        >
          {(field) => (
            <RAGFlowSelect
              value={field.value || 'auto'}
              onChange={field.onChange}
              options={scanPolicyOptions}
              placeholder={t('common.selectPlaceholder', 'Select value')}
            />
          )}
        </RAGFlowFormItem>
      )}
    </div>
  );
}
