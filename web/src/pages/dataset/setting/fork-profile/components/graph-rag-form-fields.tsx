/*
 *  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
 *
 *  Licensed under the Apache License, Version 2.0 (the "License");
 *  you may not use this file except in compliance with the License.
 *  You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 *  Unless required by applicable law or agreed to in writing, software
 *  distributed under the License is distributed on an "AS IS" BASIS,
 *  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 *  See the License for the specific language governing permissions and
 *  limitations under the License.
 */

import { FormLayout } from '@/constants/form';
import { DocumentParserType } from '@/constants/knowledge';
import { useTranslate } from '@/hooks/common-hooks';
import type { GraphRagEffectiveLimits } from '@/interfaces/database/dataset';
import { cn } from '@/lib/utils';
import { useResourceTenantId } from '@/pages/dataset/contexts/knowledge-base-context';
import { LLMModelItem } from './llm-model-item';
import { upperFirst } from 'lodash';
import { UnavailableNote } from './run-refusal-note';
import { useCallback, useMemo } from 'react';
import { useFormContext, useWatch } from 'react-hook-form';
import { EntityTypesFormField } from '@/components/entity-types-form-field';
import { FormContainer } from '@/components/form-container';
import { SliderInputFormField } from '@/components/slider-input-form-field';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { NumberInput } from '@/components/ui/input';
import { RAGFlowSelect } from '@/components/ragflow-select';
import { Switch } from '@/components/ui/switch';
import { Textarea } from '@/components/ui/textarea';

const excludedTagParseMethods = [
  DocumentParserType.Table,
  DocumentParserType.KnowledgeGraph,
  DocumentParserType.Tag,
];

export const showTagItems = (parserId: DocumentParserType) => {
  return !excludedTagParseMethods.includes(parserId);
};

const enum MethodValue {
  General = 'general',
  Light = 'light',
  NER = 'ner',
}

export const excludedParseMethods = [
  DocumentParserType.Table,
  DocumentParserType.Resume,
  DocumentParserType.Picture,
  DocumentParserType.KnowledgeGraph,
  DocumentParserType.Qa,
  DocumentParserType.Tag,
];

export const showGraphRagItems = (parserId: DocumentParserType | undefined) => {
  return !excludedParseMethods.some((x) => x === parserId);
};

type GraphRagItemsProps = {
  marginBottom?: boolean;
  className?: string;
  effectiveLimits?: GraphRagEffectiveLimits;
};

export function UseGraphRagFormField() {
  const form = useFormContext();
  const { t } = useTranslate('knowledgeConfiguration');

  return (
    <FormField
      control={form.control}
      name="parser_config.graphrag.use_graphrag"
      render={() => (
        <FormItem defaultChecked={false} className=" items-center space-y-0 ">
          <div className="flex items-center gap-1">
            <FormLabel
              tooltip={t('useGraphRagTip')}
              className="text-sm whitespace-break-spaces w-1/4"
            >
              {t('useGraphRag')}
            </FormLabel>
            <div className="w-3/4">
              <UnavailableNote messageKey="knowledgeConfiguration.forkUnavailableGenerate" />
            </div>
          </div>
          <div className="flex pt-1">
            <div className="w-1/4"></div>
            <FormMessage />
          </div>
        </FormItem>
      )}
    />
  );
}

// The three types "table", "resume" and "one" do not display this configuration.
const GraphRagItems = function GraphRagItems({
  marginBottom = false,
  className = 'p-10',
  effectiveLimits,
}: GraphRagItemsProps) {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();
  const ownerTenantId = useResourceTenantId();

  const useRaptor = useWatch({
    control: form.control,
    name: 'parser_config.graphrag.use_graphrag',
  });

  const methodOptions = useMemo(() => {
    return [MethodValue.Light, MethodValue.General /*, MethodValue.NER*/].map(
      (x) => ({
        value: x,
        label: x === MethodValue.NER ? 'NER' : upperFirst(x),
      }),
    );
  }, []);

  const promptProfileOptions = useMemo(
    () => [
      { value: 'legacy', label: t('graphRagPromptProfileLegacy') },
      { value: 'compact', label: t('graphRagPromptProfileCompact') },
    ],
    [t],
  );
  const preAdmissionSplitOptions = useMemo(
    () => [
      { value: 'off', label: t('graphRagPreAdmissionSplitOff') },
      { value: 'dense', label: t('graphRagPreAdmissionSplitDense') },
    ],
    [t],
  );
  const descriptionConsolidationOptions = useMemo(
    () => [
      { value: 'llm', label: t('graphRagDescriptionConsolidationLlm') },
      {
        value: 'deterministic',
        label: t('graphRagDescriptionConsolidationDeterministic'),
      },
    ],
    [t],
  );

  const renderWideTooltip = useCallback(
    (title: React.ReactNode | string) => {
      return typeof title === 'string' ? t(title) : title;
    },
    [t],
  );

  return (
    <FormContainer className={cn({ 'mb-4': marginBottom }, className)}>
      <LLMModelItem
        label={t('globalIndexModel')}
        name={'parser_config.llm_id'}
        ownerTenantId={ownerTenantId}
      />
      <UseGraphRagFormField />
      {useRaptor && (
        <>
          <EntityTypesFormField
            name="parser_config.graphrag.entity_types"
            addButtonTestId="ds-settings-graph-entity-types-add-btn"
            inputTestId="ds-settings-graph-entity-types-input"
          ></EntityTypesFormField>
          <FormField
            control={form.control}
            name="parser_config.graphrag.method"
            render={({ field }) => (
              <FormItem className=" items-center space-y-0 ">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-nowrap w-1/4"
                    tooltip={renderWideTooltip(
                      <div
                        dangerouslySetInnerHTML={{
                          __html: t('graphRagMethodTip'),
                        }}
                      ></div>,
                    )}
                  >
                    {t('graphRagMethod')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <RAGFlowSelect
                        {...field}
                        options={methodOptions}
                        triggerTestId="ds-settings-graph-method-select"
                      ></RAGFlowSelect>
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_prompt_profile"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-nowrap w-1/4"
                    tooltip={t('graphRagPromptProfileTip')}
                  >
                    {t('graphRagPromptProfile')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <RAGFlowSelect
                        {...field}
                        value={field.value ?? 'legacy'}
                        options={promptProfileOptions}
                        triggerTestId="ds-settings-graph-prompt-profile-select"
                      />
                    </FormControl>
                  </div>
                </div>
                <FormMessage />
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_pre_admission_split_mode"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-nowrap w-1/4"
                    tooltip={t('graphRagPreAdmissionSplitTip')}
                  >
                    {t('graphRagPreAdmissionSplit')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <RAGFlowSelect
                        {...field}
                        value={field.value ?? 'off'}
                        options={preAdmissionSplitOptions}
                        triggerTestId="ds-settings-graph-pre-admission-split-select"
                      />
                    </FormControl>
                  </div>
                </div>
                <FormMessage />
              </FormItem>
            )}
          />

          <SliderInputFormField
            name="parser_config.graphrag.entity_extract_dense_source_token_budget"
            label={t('graphRagDenseSourceTokenBudget')}
            tooltip={t('graphRagDenseSourceTokenBudgetTip')}
            max={8196}
            min={128}
            step={1}
            defaultValue={2048}
            layout={FormLayout.Horizontal}
            sliderTestId="ds-settings-graph-dense-source-token-budget-slider"
            numberInputTestId="ds-settings-graph-dense-source-token-budget-input"
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_description_consolidation_mode"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-nowrap w-1/4"
                    tooltip={t('graphRagDescriptionConsolidationTip')}
                  >
                    {t('graphRagDescriptionConsolidation')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <RAGFlowSelect
                        {...field}
                        value={field.value ?? 'llm'}
                        options={descriptionConsolidationOptions}
                        triggerTestId="ds-settings-graph-description-consolidation-select"
                      />
                    </FormControl>
                  </div>
                </div>
                <FormMessage />
              </FormItem>
            )}
          />

          <SliderInputFormField
            name="parser_config.graphrag.batch_chunk_token_size"
            label={t('graphRagBatchChunkTokenSize')}
            tooltip={t('graphRagBatchChunkTokenSizeTip')}
            max={8196}
            min={512}
            step={1}
            defaultValue={4096}
            layout={FormLayout.Horizontal}
            sliderTestId="ds-settings-graph-batch-chunk-token-size-slider"
            numberInputTestId="ds-settings-graph-batch-chunk-token-size-input"
          ></SliderInputFormField>

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_max_completion_tokens"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagMaxCompletionTokensTip')}
                  >
                    {t('graphRagMaxCompletionTokens')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <NumberInput
                        {...field}
                        value={field.value ?? 4096}
                        min={0}
                        step={1}
                        onChange={field.onChange}
                        data-testid="ds-settings-graph-max-completion-tokens-input"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_max_prompt_tokens"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagMaxPromptTokensTip')}
                  >
                    {t('graphRagMaxPromptTokens')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <NumberInput
                        {...field}
                        value={field.value ?? 24576}
                        min={0}
                        step={1}
                        onChange={field.onChange}
                        data-testid="ds-settings-graph-max-prompt-tokens-input"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <SliderInputFormField
            name="parser_config.graphrag.entity_extract_max_gleanings"
            label={t('graphRagMaxGleanings')}
            tooltip={t('graphRagMaxGleaningsTip')}
            max={5}
            min={0}
            step={1}
            defaultValue={2}
            layout={FormLayout.Horizontal}
            sliderTestId="ds-settings-graph-max-gleanings-slider"
            numberInputTestId="ds-settings-graph-max-gleanings-input"
          ></SliderInputFormField>

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_max_requests_per_minute"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagMaxRequestsPerMinuteTip')}
                  >
                    {t('graphRagMaxRequestsPerMinute')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <NumberInput
                        {...field}
                        value={field.value ?? 0}
                        min={0}
                        step={1}
                        onChange={field.onChange}
                        data-testid="ds-settings-graph-max-requests-per-minute-input"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_max_parallel_documents"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagMaxParallelDocumentsTip')}
                  >
                    {t('graphRagMaxParallelDocuments')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <NumberInput
                        {...field}
                        value={field.value ?? 0}
                        min={0}
                        step={1}
                        onChange={field.onChange}
                        data-testid="ds-settings-graph-max-parallel-documents-input"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_max_concurrent_requests"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagMaxConcurrentRequestsTip')}
                  >
                    {t('graphRagMaxConcurrentRequests')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <NumberInput
                        {...field}
                        value={field.value ?? 4}
                        min={0}
                        step={1}
                        onChange={field.onChange}
                        data-testid="ds-settings-graph-max-concurrent-requests-input"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_request_timeout_seconds"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagRequestTimeoutTip')}
                  >
                    {t('graphRagRequestTimeout')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <NumberInput
                        {...field}
                        value={field.value ?? 300}
                        min={30}
                        max={3600}
                        step={1}
                        onChange={field.onChange}
                        data-testid="ds-settings-graph-request-timeout-input"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_stream"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagStreamTip')}
                  >
                    {t('graphRagStream')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <Switch
                        checked={field.value ?? false}
                        onCheckedChange={field.onChange}
                        data-testid="ds-settings-graph-stream-switch"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          {effectiveLimits && (
            <div
              className="rounded border border-border p-3 text-sm"
              data-testid="ds-settings-graph-effective-limits"
            >
              <div className="font-medium">{t('graphRagEffectiveLimits')}</div>
              {!effectiveLimits.available && (
                <div className="text-text-secondary">
                  {t('graphRagEffectiveLimitsUnavailable')}
                </div>
              )}
              <div>
                {t('graphRagEffectiveLimitsContext', {
                  mode: effectiveLimits.context.mode,
                  configured: effectiveLimits.context.configured,
                  effective: effectiveLimits.context.effective,
                })}
              </div>
              <div>
                {t('graphRagEffectiveLimitsTokens', {
                  completionMode: effectiveLimits.completion_tokens.mode,
                  completion: effectiveLimits.completion_tokens.effective,
                  promptMode: effectiveLimits.prompt_tokens.mode,
                  prompt: effectiveLimits.prompt_tokens.effective,
                })}
              </div>
              <div>
                {t('graphRagEffectiveLimitsConcurrency', {
                  requestMode: effectiveLimits.request_concurrency.mode,
                  request: effectiveLimits.request_concurrency.effective,
                  documentMode: effectiveLimits.parallel_documents.mode,
                  documents: effectiveLimits.parallel_documents.effective,
                })}
              </div>
              <div>
                {effectiveLimits.deployment_ceilings_scope ===
                  'per_executor_process' &&
                  t('graphRagEffectiveLimitsPerExecutorProcess')}
              </div>
              <div>
                {t('graphRagEffectiveLimitsCeilings', {
                  chats:
                    effectiveLimits.deployment_ceilings.MAX_CONCURRENT_CHATS,
                  chunks:
                    effectiveLimits.deployment_ceilings
                      .MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK,
                })}
              </div>
            </div>
          )}

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_context_window_tokens"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagContextWindowTokensTip')}
                  >
                    {t('graphRagContextWindowTokens')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <NumberInput
                        {...field}
                        value={field.value ?? 0}
                        min={0}
                        step={1}
                        onChange={field.onChange}
                        data-testid="ds-settings-graph-context-window-tokens-input"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.build_subgraph_idle_timeout_seconds"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    className="text-sm whitespace-break-spaces w-1/4"
                    tooltip={t('graphRagIdleTimeoutSecondsTip')}
                  >
                    {t('graphRagIdleTimeoutSeconds')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <NumberInput
                        {...field}
                        value={field.value ?? 0}
                        min={0}
                        max={86400}
                        step={1}
                        onChange={field.onChange}
                        data-testid="ds-settings-graph-idle-timeout-seconds-input"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.entity_extract_system_prompt_prefix"
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-start">
                  <FormLabel
                    className="text-sm whitespace-nowrap w-1/4"
                    tooltip={t('graphRagSystemPromptPrefixTip')}
                  >
                    {t('graphRagSystemPromptPrefix')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <Textarea
                        {...field}
                        value={field.value ?? ''}
                        rows={2}
                        maxLength={4096}
                        placeholder="/no_think"
                        data-testid="ds-settings-graph-system-prompt-prefix-textarea"
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.resolution"
            render={({ field }) => (
              <FormItem className=" items-center space-y-0 ">
                <div className="flex items-center">
                  <FormLabel
                    tooltip={renderWideTooltip('resolutionTip')}
                    className="text-sm whitespace-nowrap w-1/4"
                  >
                    {t('resolution')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <Switch
                        checked={field.value}
                        onCheckedChange={field.onChange}
                        data-testid="ds-settings-graph-entity-resolution-switch"
                      ></Switch>
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name="parser_config.graphrag.community"
            render={({ field }) => (
              <FormItem className=" items-center space-y-0 ">
                <div className="flex items-center">
                  <FormLabel
                    tooltip={renderWideTooltip('communityTip')}
                    className="text-sm whitespace-nowrap w-1/4"
                  >
                    {t('community')}
                  </FormLabel>
                  <div className="w-3/4">
                    <FormControl>
                      <Switch
                        checked={field.value}
                        onCheckedChange={field.onChange}
                        data-testid="ds-settings-graph-community-reports-switch"
                      ></Switch>
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className="w-1/4"></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />
          {/* {showGenerateItem && (
            <div className="w-full flex items-center">
              <div className="text-sm whitespace-nowrap w-1/4">
                {t('extractKnowledgeGraph')}
              </div>
              <GenerateLogButton
                className="w-3/4 text-text-secondary"
                status={1}
                type={GenerateType.KnowledgeGraph}
              />
            </div>
          )} */}
        </>
      )}
    </FormContainer>
  );
};

export default GraphRagItems;
