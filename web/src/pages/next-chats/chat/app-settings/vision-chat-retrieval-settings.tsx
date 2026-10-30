import { ModelTreeSelect } from '@/components/model-tree-select';
import { SelectWithSearch } from '@/components/originui/select-with-search';
import { SliderInputFormField } from '@/components/slider-input-form-field';
import { SwitchFormField } from '@/components/switch-form-field';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { useFormContext, useWatch } from 'react-hook-form';

/**
 * The chat's vision retrieval and grounding settings, shown when a selected
 * dataset has Vision RAG enabled. The lab refuses chat turns that name a
 * vision reranker; the select stays writable and says so while one is set.
 */
export function VisionChatRetrievalSettings() {
  const form = useFormContext();
  const visionRerankId = useWatch({
    control: form.control,
    name: 'llm_setting.vision_rerank_id',
  });
  const tenantVisionRerankId = useWatch({
    control: form.control,
    name: 'llm_setting.tenant_vision_rerank_id',
  });

  return (
    <div className="space-y-4 rounded-lg border border-border p-4">
      <div className="space-y-1">
        <div className="text-sm font-medium text-text-primary">
          Vision Retrieval
        </div>
        <p className="text-xs text-text-secondary">
          Tune text/page-sparse/vision fusion for this chat and optionally
          expand top vision hits through the IMAGE2TEXT model.
        </p>
      </div>
      <FormField
        control={form.control}
        name="llm_setting.vision_rrf_weights"
        render={({ field }) => (
          <FormItem>
            <FormLabel tooltip="Comma-separated weights for text,page-sparse,vision branches. Example: 0.5,0.2,0.3. Default: 0.25,0.10,0.65.">
              Vision RRF Weights
            </FormLabel>
            <FormControl>
              <Input {...field} placeholder="0.25,0.10,0.65" />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <SliderInputFormField
        name="llm_setting.vision_rrf_k"
        label="Vision RRF K"
        tooltip="RRF smoothing constant used when fusing text, sparse, and vision branches. Default: 60."
        min={1}
        max={1000}
        step={1}
        numberInputClassName="w-14"
      />
      <SliderInputFormField
        name="llm_setting.vision_candidate_k"
        label="Vision Candidate K"
        tooltip="Number of candidate pages to prefetch via dense row-mean pooling before late-interaction reranking. Higher values search more broadly but cost more compute. Default: 128."
        min={1}
        max={512}
        step={1}
        numberInputClassName="w-14"
      />
      <SliderInputFormField
        name="llm_setting.vision_topk"
        label="Vision Top-K"
        tooltip="Maximum number of pages/regions returned by the vision late-interaction branch before RRF fusion. Default: 20."
        min={1}
        max={64}
        step={1}
        numberInputClassName="w-14"
      />
      <SliderInputFormField
        name="llm_setting.vision_sparse_topk"
        label="Vision Sparse Top-K"
        tooltip="Maximum number of results from the page-sparse branch before RRF fusion. Only effective when sparse mode is enabled on the dataset. Default: 24."
        min={1}
        max={64}
        step={1}
        numberInputClassName="w-14"
      />
      <FormField
        control={form.control}
        name="llm_setting.vision_rerank_id"
        render={({ field }) => (
          <FormItem>
            <FormLabel tooltip="Optional cross-modal reranker applied to retrieved page images before fusion. Default: none.">
              Vision Rerank Model
            </FormLabel>
            <FormControl>
              <ModelTreeSelect
                allowClear
                {...field}
                modelTypes={['vision_rerank']}
                onChange={(value) => {
                  field.onChange(value);
                  form.setValue('llm_setting.tenant_vision_rerank_id', null, {
                    shouldDirty: true,
                  });
                }}
                placeholder="Select value"
              />
            </FormControl>
            <FormMessage />
            {(!!visionRerankId || !!tenantVisionRerankId) && (
              <p
                className="text-xs text-state-warning"
                data-testid="chat-settings-run-refusal-vision_rerank"
              >
                Chat turns are refused while a vision reranker is set
                (vision_rerank).
              </p>
            )}
          </FormItem>
        )}
      />
      <SwitchFormField
        name="llm_setting.vision_answer_expansion"
        label="Enrich image content with VLM"
        tooltip="Runs a one-shot VLM pass over image-bearing chunks to produce a richer text description (helpful for symbol-heavy pages, garbled OCR, or figure captions the parser misread). The final answer is then composed from this enriched text via the standard text-RAG pipeline. Automatically suppressed when 'VLM-grounded answer pipeline' is on. Default: off."
      />
      <SwitchFormField
        name="llm_setting.vision_multimodal_answer"
        label="VLM-grounded answer pipeline"
        tooltip="When enabled, retrieved evidence — both page images and text excerpts in mixed-modality turns — passes through a grounded VLM extraction step with per-evidence identifier discipline before the final answer. Higher quality, higher latency. When disabled, the answer is composed from parser-extracted text via the standard text-RAG pipeline; vision retrieval is unaffected either way. Default: off."
      />
      <SliderInputFormField
        name="llm_setting.vision_rerank_min_relative"
        label="Vision Rerank Min Relative Score"
        tooltip="Drops vision candidates whose rerank score is less than this fraction of the top candidate's score. Higher values are stricter (fewer candidates survive); 0 disables the gate. The primary defence against off-topic vision pages contaminating the answer for text-leaning questions. Only effective when a Vision Rerank Model is selected — leaving the model field empty means no external vision reranker runs (the multivector MaxSim score from the vision retrieval pass is used as-is); it does not disable retrieval-side hybrid scoring on the text/sparse branches. Default: 0.85."
        min={0}
        max={1}
        step={0.05}
        numberInputClassName="w-14"
      />
      <SwitchFormField
        name="llm_setting.structured_citation_attribution"
        label="Structured Citation Attribution"
        tooltip="When on, the answer model writes semantic claim anchors ({{CLAIM:cN}}) instead of [ID:N] markers; the backend then attributes each claim to the strongest evidence block via an entailment judge before rendering final [ID:N] citations. Reduces wrong-figure attachments (e.g. 'Fig. 24' next to text that doesn't belong to Figure 24). When off, the model writes [ID:N] directly and only lexical alignment runs. Default: off."
      />
      <SwitchFormField
        name="llm_setting.vision_grounding_enabled"
        label="Patch Grounding"
        tooltip="Retrieval-side patch localization. When enabled, top vision page candidates can be localized to the most relevant parser/layout region before fusion. Turning it off disables that retrieval-side localization only; the VLM-grounded answer pipeline can still send selected pages/crops to the Stage 1 VLM when that setting is enabled. Default: on."
      />
      <FormField
        control={form.control}
        name="llm_setting.vision_grounding_id"
        render={({ field }) => (
          <FormItem>
            <FormLabel tooltip="VLM used to extract visible evidence from page images (Stage 1). Falls back to the chat model if it is VLM-capable, otherwise to the tenant default IMAGE2TEXT model. Default: none.">
              Vision Grounding Model
            </FormLabel>
            <FormControl>
              <ModelTreeSelect
                allowClear
                {...field}
                modelTypes={['vision']}
                onChange={(value) => {
                  field.onChange(value);
                  form.setValue(
                    'llm_setting.tenant_vision_grounding_id',
                    null,
                    { shouldDirty: true },
                  );
                }}
                placeholder="Select value"
              />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <SliderInputFormField
        name="llm_setting.vision_grounding_topk"
        label="Grounding Top-K (regions)"
        tooltip="Number of top-relevance evidence REGIONS to ground (a region's page + crop + continuation pages count as one, so evidence is never cut mid-region). Regions are grounded across batches each sized to the provider's per-request image cap, and the effective count is automatically bounded by the answer model's token budget so it can never overflow. Also caps the retrieval-time patch-grounding pass. Higher = more comprehensive answers, more latency/cost. Default: 12."
        min={1}
        max={200}
        step={1}
        numberInputClassName="w-14"
      />
      <FormField
        control={form.control}
        name="llm_setting.vision_grounding_budget_mode"
        render={({ field }) => (
          <FormItem>
            <FormLabel tooltip="How many of the Top-K region slots actually get grounded. Fixed: always fill up to Top-K (default — safest breadth; low-scoring but relevant cross-document evidence keeps its slot). Relevance-sized: only ground candidates within the 'Min relative rerank score' bound of the best candidate, using Top-K as a ceiling — fewer wasted grounding calls and lower latency/cost, at the risk of trimming breadth on queries whose relevant evidence scores low.">
              Grounding budget mode
            </FormLabel>
            <FormControl>
              <SelectWithSearch
                {...field}
                value={field.value ?? 'fixed'}
                options={[
                  { label: 'Fixed (fill Top-K)', value: 'fixed' },
                  {
                    label: 'Relevance-sized (Top-K as ceiling)',
                    value: 'relevance',
                  },
                ]}
                placeholder="Fixed (fill Top-K)"
              />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <SliderInputFormField
        name="llm_setting.vision_grounding_regions_per_batch"
        label="Regions per grounding batch"
        tooltip="How many evidence regions to put in each grounding call. 0 = automatic (pack as many as fit the provider's per-request image cap). Set to 1 to ground each region in isolation (useful for diagnosing whether evidence/citations get confused when several regions share one call). Lower = more, smaller calls. Default: 0 (auto)."
        min={0}
        max={30}
        step={1}
        numberInputClassName="w-14"
      />
      <SliderInputFormField
        name="llm_setting.vision_grounding_parallel_batches"
        label="Parallel grounding batches"
        tooltip="How many grounding batches to run concurrently. 1 = sequential (safest for provider rate limits). Higher cuts latency on high region counts (e.g. 40 regions ÷ a 10-image cap = ~12 calls), at the cost of more concurrent provider requests (429 risk, bounded by this number + per-batch retry). Default: 1."
        min={1}
        max={12}
        step={1}
        numberInputClassName="w-14"
      />
      <SliderInputFormField
        name="llm_setting.vision_grounding_max_completion_tokens"
        label="Grounding max output tokens"
        tooltip="Cap on Stage-1 grounder OUTPUT tokens only (not the answer). Chat backends drop max_tokens, so this is sent as max_completion_tokens. 0 = unlimited (provider default). Default 2048 stops a single region from generating for minutes. Raise or set 0 if a dense table needs a longer transcription."
        min={0}
        max={8192}
        step={64}
        numberInputClassName="w-16"
      />
    </div>
  );
}
