'use client';

import { Collapse } from '@/components/collapse';
import { CrossLanguageFormField } from '@/components/cross-language-form-field';
import { useSelectedDatasetsHaveVision } from '@/components/knowledge-base-item';
import { MetadataFilter } from '@/components/metadata-filter';
import {
  ModelTreeSelectFormField,
  ModelTypeMap,
} from '@/components/model-tree-select';
import { RerankCandidatesCountFormField } from '@/components/rerank-candidates-count-item';
import { RerankFormFields } from '@/components/rerank';
import { SimilaritySliderFormField } from '@/components/similarity-slider';
import { SliderInputFormField } from '@/components/slider-input-form-field';
import { SwitchFormField } from '@/components/switch-form-field';
import { TopNFormField } from '@/components/top-n-item';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Textarea } from '@/components/ui/textarea';
import { WebSearchFormField } from '@/components/web-search-form-field';
import { useFetchAgenticRagConfig } from '@/hooks/use-chat-request';
import { prefixName } from '@/utils/form';
import { getDirAttribute } from '@/utils/text-direction';
import { useFormContext } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';
import { AgenticTemplateFormField } from './agentic-template-form-field';
import { DynamicVariableForm } from './dynamic-variable';
import { VisionChatRetrievalSettings } from './vision-chat-retrieval-settings';

interface ChatPromptEngineProps {
  prefix?: string;
  advancedSettingOpen?: boolean;
  onAdvancedSettingOpenChange?: (open: boolean) => void;
  naiveSettingOpen?: boolean;
  onNaiveSettingOpenChange?: (open: boolean) => void;
  agenticSettingOpen?: boolean;
  onAgenticSettingOpenChange?: (open: boolean) => void;
}

export function ChatPromptEngine({
  prefix = '',
  advancedSettingOpen,
  onAdvancedSettingOpenChange,
  naiveSettingOpen,
  onNaiveSettingOpenChange,
  agenticSettingOpen,
  onAgenticSettingOpenChange,
}: ChatPromptEngineProps) {
  const { t } = useTranslation();
  const form = useFormContext();
  const { id } = useParams();
  // Keep the default config available even when the advanced panel is collapsed.
  const { data: agenticConfig } = useFetchAgenticRagConfig(id);
  const systemPromptValue = form.watch(
    prefixName(prefix, 'prompt_config.system'),
  );

  const emptyResponseValue = form.watch(
    prefixName(prefix, 'prompt_config.empty_response'),
  );
  const hasVision = useSelectedDatasetsHaveVision();

  return (
    <Collapse
      title={t('flow.advancedSettings')}
      open={advancedSettingOpen}
      onOpenChange={onAdvancedSettingOpenChange}
    >
      <div className="space-y-8">
        <SwitchFormField
          name={prefixName(prefix, 'prompt_config.quote')}
          label={t('chat.quote')}
          tooltip={t('chat.quoteTip')}
        ></SwitchFormField>
        <SwitchFormField
          name={prefixName(prefix, 'prompt_config.tts')}
          label={t('chat.tts')}
          tooltip={t('chat.ttsTip')}
        ></SwitchFormField>
        <WebSearchFormField prefix={prefix} />
        <MetadataFilter></MetadataFilter>

        <Collapse
          title={t('chat.naiveSettings')}
          open={naiveSettingOpen}
          onOpenChange={onNaiveSettingOpenChange}
        >
          <div className="space-y-8">
            <FormField
              control={form.control}
              name={prefixName(prefix, 'prompt_config.empty_response')}
              render={({ field }) => (
                <FormItem>
                  <FormLabel tooltip={t('chat.emptyResponseTip')}>
                    {t('chat.emptyResponse')}
                  </FormLabel>
                  <FormControl>
                    <Textarea
                      {...field}
                      placeholder={t('chat.emptyResponsePlaceholder')}
                      dir={getDirAttribute(emptyResponseValue || '')}
                    ></Textarea>
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <SwitchFormField
              name={prefixName(prefix, 'prompt_config.keyword')}
              label={t('chat.keyword')}
              tooltip={t('chat.keywordTip')}
            ></SwitchFormField>
            <FormField
              control={form.control}
              name={prefixName(prefix, 'prompt_config.system')}
              render={({ field }) => (
                <FormItem>
                  <FormLabel>{t('chat.system')}</FormLabel>
                  <FormControl>
                    <Textarea
                      {...field}
                      rows={8}
                      placeholder={t('chat.systemPlaceholder')}
                      className="overflow-y-auto"
                      dir={getDirAttribute(systemPromptValue || '')}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <SimilaritySliderFormField
              isTooltipShown
              similarityName={prefixName(prefix, 'similarity_threshold')}
              similarityWeightName={prefixName(
                prefix,
                'keywords_similarity_weight',
              )}
            ></SimilaritySliderFormField>
            <RerankCandidatesCountFormField
              name={prefixName(prefix, 'rerank_candidates_count')}
            ></RerankCandidatesCountFormField>
            <TopNFormField name={prefixName(prefix, 'top_n')}></TopNFormField>

            <RerankFormFields prefix={prefix}></RerankFormFields>
            {/* These keys drive the shared answer and retrieval path whether or
                not a dataset is vision, so they sit outside the vision block. */}
            <SliderInputFormField
              name="llm_setting.rerank_blend_alpha"
              label="Hybrid Rerank Blend Alpha"
              defaultValue={0.7}
              tooltip="Post-fusion blend between the external reranker score and the pre-rerank RRF topical score. 1.0 trusts the reranker only; 0.0 keeps RRF order only. Left at its default (not overridden), the EFFECTIVE default is modality-aware, applied by the backend: vision datasets use 0.7 (reranker-led with 30% topical anchoring, which stops a multimodal reranker over-promoting figure pages over text-topical ones); text-only chats use 1.0 (pure reranker — no figures to over-promote). Drag the slider to pin an explicit value for this chat. Only applies when an external reranker scores the fused candidates."
              min={0}
              max={1}
              step={0.05}
              numberInputClassName="w-14"
              numberInputTestId="chat-settings-rerank-blend-alpha-input"
            />
            <SwitchFormField
              name="llm_setting.answer_faithfulness_check"
              label="Answer Faithfulness Check"
              tooltip="After an answer is generated, runs a single LLM-as-judge call against the same answer model to verify substantive claims against the retrieved evidence. On REJECT, the answer is not hidden or replaced; a visible faithfulness notice is prepended for non-streaming answers or appended at stream finalization. Adds ~1-2s latency per turn. Default: on."
            />
            <SliderInputFormField
              name="llm_setting.conversation_memory_context_size"
              label="Conversation Memory Size"
              tooltip="Conversation memory context size. Controls how many tokens of compact chat context, prior evidence, and recent turns are carried into follow-up planning. Larger values preserve longer threads; smaller values compact earlier. Default: 8000."
              min={1000}
              max={32000}
              step={1000}
              numberInputClassName="w-20"
            />
            {hasVision && <VisionChatRetrievalSettings />}
            <CrossLanguageFormField
              name={prefixName(prefix, 'prompt_config.cross_languages')}
            ></CrossLanguageFormField>
            <SwitchFormField
              name={prefixName(prefix, 'prompt_config.refine_multiturn')}
              label={t('chat.multiTurn')}
              tooltip={t('chat.multiTurnTip')}
            ></SwitchFormField>
            <DynamicVariableForm
              name={prefixName(prefix, 'prompt_config.parameters')}
            ></DynamicVariableForm>
          </div>
        </Collapse>

        <Collapse
          title={t('chat.agenticSettings')}
          open={agenticSettingOpen}
          onOpenChange={onAgenticSettingOpenChange}
        >
          <div className="space-y-8">
            <ModelTreeSelectFormField
              name={prefixName(prefix, 'decision_id')}
              label={t('chat.decisionModel')}
              tooltip={t('chat.decisionModelTip')}
              modelTypes={ModelTypeMap.decision_id}
              allowClear
            />
            <AgenticTemplateFormField
              name={prefixName(prefix, 'prompt_config.agentic_rag.content')}
              config={agenticConfig}
            />
          </div>
        </Collapse>
      </div>
    </Collapse>
  );
}
