import {
  FormFieldConfig,
  FormFieldType,
  RenderField,
} from '@/components/dynamic-form';
import { ModelTreeSelect, ModelTypeMap } from '@/components/model-tree-select';
import {
  SelectWithSearch,
  SelectWithSearchFlagOptionType,
} from '@/components/originui/select-with-search';
import { SliderInputFormField } from '@/components/slider-input-form-field';
import { Button } from '@/components/ui/button';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { Spin } from '@/components/ui/spin';
import { Switch } from '@/components/ui/switch';
import {
  ELEMENT_GROUPING_OFF_PATCH,
  ELEMENT_GROUPING_ON_PATCH,
  isElementGroupingActive,
} from './element-grouping';
import { LlmModelType } from '@/constants/knowledge';
import { useCommonTranslation, useTranslate } from '@/hooks/common-hooks';
import { useSelectLlmOptionsByModelType } from '@/hooks/use-llm-request';
import { cn } from '@/lib/utils';
import { history } from '@/utils/simple-history-util';
import { t } from 'i18next';
import { Settings } from 'lucide-react';
import { useCallback, useContext, useEffect, useMemo, useState } from 'react';
import {
  ControllerRenderProps,
  FieldValues,
  useFormContext,
  useWatch,
} from 'react-hook-form';
import { useLocation } from 'react-router';
import { DataSetContext } from '../dataset-context';
import { LLMModelItem } from '../components/llm-model-item';
import {
  RunRefusalNote,
  UnavailableNote,
} from '../components/run-refusal-note';
import { symbolDomainOptions } from '../components/symbol-domain-options';
import { useSymbolMaps } from '../components/use-symbol-maps';
import {
  refusesArtifactHeadingPrefix,
  refusesLlmExtras,
  refusesParser,
  refusesVisualGraph,
} from '../run-refusals';
import { MetadataType } from '../../../components/metedata/constant';
import {
  useManageMetadata,
  util,
} from '../../../components/metedata/hooks/use-manage-modal';

import { RAGFlowAvatar } from '@/components/ragflow-avatar';
import {
  IBuiltInMetadataItem,
  IMetaDataReturnJSONSettings,
} from '../../../components/metedata/interface';
import { ManageMetadataModal } from '../../../components/metedata/manage-modal';
import {
  useOwnerTenantId,
  useKnowledgeBaseContext,
} from '../../../contexts/knowledge-base-context';
import {
  useHandleKbEmbedding,
  useHasParsedDocument,
  useSelectChunkMethodList,
} from '../hooks';
interface IProps {
  line?: 1 | 2;
  isEdit?: boolean;
  label?: string;
  name?: string;
}
export function ChunkMethodItem(props: IProps) {
  const { line, name = 'parser_id' } = props;
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();
  const parserList = useSelectChunkMethodList();
  const method = useWatch({ control: form.control, name });

  return (
    <FormField
      control={form.control}
      name={name}
      render={({ field }) => (
        <FormItem className="items-center gap-1">
          <div
            className={line === 1 ? 'flex items-center' : 'flex flex-col gap-1'}
          >
            <FormLabel
              required
              tooltip={t('chunkMethodTip')}
              className={cn('text-sm', {
                'w-1/4 whitespace-pre-wrap': line === 1,
              })}
            >
              {t('builtIn')}
            </FormLabel>
            <div className={line === 1 ? 'w-3/4' : 'w-full'}>
              <FormControl>
                <SelectWithSearch
                  {...field}
                  options={parserList}
                  placeholder={t('chunkMethodPlaceholder')}
                />
              </FormControl>
            </div>
          </div>
          <div className="flex pt-1">
            <div className={line === 1 ? 'w-1/4' : ''}></div>
            <div className={line === 1 ? 'w-3/4' : ''}>
              <RunRefusalNote
                code="parser"
                shown={!!method && refusesParser(method, 'DeepDOC')}
              />
              <FormMessage />
            </div>
          </div>
        </FormItem>
      )}
    />
  );
}

export const EmbeddingSelect = ({
  isEdit,
  field,
  name,
  disabled = false,
  testId,
  ownerTenantId,
}: {
  isEdit: boolean;
  field: FieldValues;
  name?: string;
  disabled?: boolean;
  testId?: string;
  ownerTenantId?: string;
}) => {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();
  const { handleChange } = useHandleKbEmbedding();

  const oldValue = useMemo(() => {
    const embdStr = form.getValues(name || 'embedding_model');
    return embdStr || '';
  }, [form, name]);
  const [loading, setLoading] = useState(false);
  return (
    <Spin
      spinning={loading}
      className={cn('rounded-lg after:bg-bg-base', {
        'opacity-20': loading,
      })}
    >
      <ModelTreeSelect
        modelTypes={ModelTypeMap.embd_id}
        onChange={async (value) => {
          field.onChange(value);
          if (isEdit && disabled) {
            setLoading(true);
            const res = await handleChange({
              embed_id: value,
            });
            if (res.code !== 0) {
              field.onChange(oldValue);
            }
            setLoading(false);
          }
        }}
        ownerTenantId={ownerTenantId}
        disabled={disabled && !isEdit}
        value={field.value}
        placeholder={t('embeddingModelPlaceholder')}
        testId={testId}
      />
    </Spin>
  );
};

export function EmbeddingModelItem({
  line = 1,
  isEdit,
  ownerTenantId,
}: IProps & { ownerTenantId?: string }) {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();
  const disabled = useHasParsedDocument(isEdit);
  return (
    <>
      <FormField
        control={form.control}
        name={'embedding_model'}
        render={({ field }) => (
          <FormItem className={cn('items-center space-y-0')}>
            <div
              className={cn('flex', {
                'items-center': line === 1,
                'flex-col gap-1': line === 2,
              })}
            >
              <FormLabel
                required
                tooltip={t('embeddingModelTip')}
                className={cn('text-sm whitespace-wrap', {
                  'w-1/4': line === 1,
                })}
              >
                {t('embeddingModel')}
              </FormLabel>
              <div
                className={cn('text-muted-foreground', { 'w-3/4': line === 1 })}
              >
                <FormControl>
                  <EmbeddingSelect
                    isEdit={!!isEdit}
                    field={field}
                    disabled={disabled}
                    testId="ds-settings-basic-embedding-model-select"
                    ownerTenantId={ownerTenantId}
                  ></EmbeddingSelect>
                </FormControl>
              </div>
            </div>
            <div className="flex pt-1">
              <div className={line === 1 ? 'w-1/4' : ''}></div>
              <FormMessage />
            </div>
          </FormItem>
        )}
      />
    </>
  );
}

export function SymbolDomainItem({ line = 1 }: IProps) {
  const { t: tCommon } = useCommonTranslation();
  const form = useFormContext();
  const { symbolMaps } = useSymbolMaps();

  return (
    <FormField
      control={form.control}
      name={'parser_config.symbol_domain'}
      render={({ field }) => (
        <FormItem className="items-center space-y-0">
          <div className="flex items-center">
            <FormLabel
              tooltip="Symbol map applied to this dataset (query expansion, answer annotation, GraphRAG glossary, gap probe). Never inferred from the dataset name — pick one explicitly, or bulk-apply a 'domain' meta field to documents instead. None = symbol contract off."
              className={cn('text-sm whitespace-wrap', {
                'w-1/4': line === 1,
              })}
            >
              Symbol Domain
            </FormLabel>
            <div className={cn('w-3/4 text-muted-foreground')}>
              <FormControl>
                <SelectWithSearch
                  {...field}
                  value={field.value ?? ''}
                  options={symbolDomainOptions(symbolMaps, field.value)}
                  placeholder={tCommon('pleaseSelect')}
                />
              </FormControl>
            </div>
          </div>
          <div className="flex pt-1">
            <div className={line === 1 ? 'w-1/4' : ''}></div>
            <FormMessage />
          </div>
        </FormItem>
      )}
    />
  );
}

export function VisionRagSettings({ line = 1 }: IProps) {
  const { t: tCommon } = useCommonTranslation();
  const form = useFormContext();
  const { knowledgeDetails } = useContext(DataSetContext);
  const hasChunks = (knowledgeDetails?.chunk_count ?? 0) > 0;
  const allOptions = useSelectLlmOptionsByModelType();
  const visionRetrievalOptions = allOptions[LlmModelType.VisionRetrieval] ?? [];
  const enabled = useWatch({
    control: form.control,
    name: 'parser_config.enable_vision_rag',
  });
  const sparseMode = useWatch({
    control: form.control,
    name: 'parser_config.vision_sparse_mode',
  });

  return (
    <div className="space-y-3 rounded-lg border border-border p-4">
      <FormField
        control={form.control}
        name={'parser_config.enable_vision_rag'}
        render={({ field }) => (
          <FormItem className="items-center space-y-0">
            <div className="flex items-center">
              <FormLabel
                tooltip={
                  hasChunks
                    ? 'Cannot toggle Vision RAG while the dataset contains chunks. Delete all documents first or create a new dataset.'
                    : 'Enable page/image retrieval for this dataset only.'
                }
                className={cn('text-sm whitespace-wrap', {
                  'w-1/4': line === 1,
                })}
              >
                Vision RAG
              </FormLabel>
              <div className={cn('w-3/4 text-muted-foreground')}>
                <FormControl>
                  <Switch
                    checked={field.value}
                    onCheckedChange={field.onChange}
                    disabled={hasChunks}
                  />
                </FormControl>
              </div>
            </div>
            <div className="flex pt-1">
              <div className={line === 1 ? 'w-1/4' : ''}></div>
              <FormMessage />
            </div>
          </FormItem>
        )}
      />

      {enabled && (
        <>
          <FormField
            control={form.control}
            name={'parser_config.vision_retrieval_id'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Vision retrieval model for page/image embeddings."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Vision Model
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <SelectWithSearch
                        {...field}
                        options={
                          visionRetrievalOptions as SelectWithSearchFlagOptionType[]
                        }
                        placeholder={tCommon('pleaseSelect')}
                        disabled={hasChunks}
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className={line === 1 ? 'w-1/4' : ''}></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_sparse_mode'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Sparse lexical branch for this Vision RAG dataset. Default: Off."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Vision Sparse
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <SelectWithSearch
                        {...field}
                        options={[
                          { label: 'Off', value: 'off' },
                          { label: 'BM25', value: 'bm25' },
                          {
                            label: 'Sentence Transformers',
                            value: 'sentence_transformers',
                          },
                          {
                            label: 'miniCOIL',
                            value: 'minicoil',
                          },
                        ]}
                        placeholder={tCommon('pleaseSelect')}
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className={line === 1 ? 'w-1/4' : ''}></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_quantization'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Multivector storage compression for this Vision RAG dataset. none = float32 (default); int8 ≈ 4x, robust; binary ≈ 32x, best on high-dim (uses query-time rescore). Only affects newly indexed documents."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Vision Quantization
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <SelectWithSearch
                        {...field}
                        options={[
                          { label: 'None (float32)', value: 'none' },
                          { label: 'int8 (~4x)', value: 'int8' },
                          { label: 'binary (~32x)', value: 'binary' },
                        ]}
                        placeholder={tCommon('pleaseSelect')}
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className={line === 1 ? 'w-1/4' : ''}></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_token_pool'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Doc-side token pooling for the stored vision multivector. none = full tokens (default); mean_2 ≈ 2x fewer; mean_4 ≈ 4x fewer (smaller storage, some accuracy trade-off). Query side stays full. Only affects newly indexed documents."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Vision Token Pool
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <SelectWithSearch
                        {...field}
                        options={[
                          { label: 'None (full tokens)', value: 'none' },
                          { label: 'mean_2 (~2x fewer)', value: 'mean_2' },
                          { label: 'mean_4 (~4x fewer)', value: 'mean_4' },
                        ]}
                        placeholder={tCommon('pleaseSelect')}
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className={line === 1 ? 'w-1/4' : ''}></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.visual_graph_enabled'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Build a visual graph over this dataset's figures (region crops incl. text-source-less tables): pixel-native adjacent + visually-similar edges into the knowledge graph. Auto-rebuilds after each ingestion batch when on. Enabling does NOT graph already-ingested documents by itself — use Build now (retroactive, no re-ingest needed). Turning it OFF is the master runtime gate: an already-built graph stays stored but is no longer used by chat (neighbor expansion and knowledge-graph retrieval both stop reading it). Builds share the vision GPU with live queries; prefer an idle window for large datasets."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Visual Graph
                  </FormLabel>
                  <div
                    className={cn(
                      'w-3/4 text-muted-foreground flex items-center gap-3',
                    )}
                  >
                    <FormControl>
                      <Switch
                        checked={!!field.value}
                        onCheckedChange={field.onChange}
                      />
                    </FormControl>
                    <UnavailableNote messageKey="knowledgeConfiguration.forkUnavailableVisualGraphBuild" />
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className={line === 1 ? 'w-1/4' : ''}></div>
                  <div className={line === 1 ? 'w-3/4' : ''}>
                    <RunRefusalNote
                      code="visual_graph"
                      shown={refusesVisualGraph(field.value)}
                    />
                    <FormMessage />
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.visual_graph_scope'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Similarity-edge scope, mirroring RAPTOR's switch. Dataset (default): visually-similar and textually-similar edges may connect different documents (cross-document discovery). File: similarity edges stay within each document. Adjacency and figure↔text structural edges are per-document either way; entity alignment is dataset-level by definition. Applies at build time."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Visual Graph Scope
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <SelectWithSearch
                        {...field}
                        value={field.value ?? 'dataset'}
                        options={[
                          { label: 'Dataset (default)', value: 'dataset' },
                          { label: 'File', value: 'file' },
                        ]}
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className={line === 1 ? 'w-1/4' : ''}></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          {[
            {
              name: 'parser_config.visual_graph_align_k',
              label: 'Visual Graph Align K',
              placeholder: '0 (off)',
              tooltip:
                'Entity↔figure alignment width (mutual rank matching in the shared text+vision space). Default 0 = alignment off; suggested starting value 8. Used at build time; needs the knowledge graph built first.',
            },
            {
              name: 'parser_config.visual_graph_neighbor_k',
              label: 'Visual Graph Neighbor K',
              placeholder: '0 (off)',
              tooltip:
                'Retrieval-side: visually-similar neighbors appended per retrieved crop at the fusion tail. Default 0 = off (retrieval unchanged); suggested starting value 2. Needs a built visual graph.',
            },
            {
              name: 'parser_config.visual_graph_text_k',
              label: 'Evidence Graph Text K',
              placeholder: '0 (off)',
              tooltip:
                "Text–text mutual-kNN width in the evidence graph (same mechanics as visual similarity, using the chunks' existing vectors — no extra model cost). Default 0 = off; suggested starting value 6. Structural text↔figure edges build regardless.",
            },
            {
              name: 'parser_config.visual_graph_text_vision_budget',
              label: 'Text–Vision Budget',
              placeholder: '0 (off)',
              tooltip:
                'Semantic text↔figure edges: the top-N text chunks by evidence-graph degree are re-encoded through the vision tower and mutually rank-matched against figures (cross_modal_similar). Default 0 = off; the budget is explicit consent to vision-tower cost at build time.',
            },
            {
              name: 'parser_config.visual_graph_cluster_size',
              label: 'Visual Cluster Size',
              placeholder: '12 (default)',
              tooltip:
                'Max figures per visual cluster (hierarchical communities over visually-similar edges). Default 12. Only used when clustering is on.',
            },
          ].map(({ name, label, tooltip, placeholder }) => (
            <FormField
              key={name}
              control={form.control}
              name={name}
              render={({ field }) => (
                <FormItem className="items-center space-y-0">
                  <div className="flex items-center">
                    <FormLabel
                      tooltip={tooltip}
                      className={cn('text-sm whitespace-wrap', {
                        'w-1/4': line === 1,
                      })}
                    >
                      {label}
                    </FormLabel>
                    <div className={cn('w-3/4 text-muted-foreground')}>
                      <FormControl>
                        <Input
                          type="number"
                          min={0}
                          placeholder={placeholder}
                          value={field.value ?? ''}
                          onChange={(e) =>
                            field.onChange(
                              e.target.value === ''
                                ? undefined
                                : Number(e.target.value),
                            )
                          }
                        />
                      </FormControl>
                    </div>
                  </div>
                  <div className="flex pt-1">
                    <div className={line === 1 ? 'w-1/4' : ''}></div>
                    <FormMessage />
                  </div>
                </FormItem>
              )}
            />
          ))}

          {[
            {
              name: 'parser_config.visual_graph_clusters',
              label: 'Visual Clusters',
              tooltip:
                'Build hierarchical visual communities (cross-document figure themes) into the knowledge graph.',
            },
            {
              name: 'parser_config.visual_graph_harvest',
              label: 'Grounding Harvest',
              tooltip:
                'Fold grounded-chat evidence (question concepts × cited crops) into the visual graph as strongest-tier depicted-in edges.',
            },
          ].map(({ name, label, tooltip }) => (
            <FormField
              key={name}
              control={form.control}
              name={name}
              render={({ field }) => (
                <FormItem className="items-center space-y-0">
                  <div className="flex items-center">
                    <FormLabel
                      tooltip={tooltip}
                      className={cn('text-sm whitespace-wrap', {
                        'w-1/4': line === 1,
                      })}
                    >
                      {label}
                    </FormLabel>
                    <div className={cn('w-3/4 text-muted-foreground')}>
                      <FormControl>
                        <Switch
                          checked={!!field.value}
                          onCheckedChange={field.onChange}
                        />
                      </FormControl>
                    </div>
                  </div>
                  <div className="flex pt-1">
                    <div className={line === 1 ? 'w-1/4' : ''}></div>
                    <FormMessage />
                  </div>
                </FormItem>
              )}
            />
          ))}

          {(sparseMode === 'sentence_transformers' ||
            sparseMode === 'minicoil') && (
            <FormField
              control={form.control}
              name={'parser_config.vision_sparse_model_id'}
              render={({ field }) => {
                const sparseModelOptions =
                  sparseMode === 'minicoil'
                    ? [
                        {
                          label: 'Qdrant/minicoil-v1',
                          value: 'Qdrant/minicoil-v1',
                        },
                      ]
                    : [
                        {
                          label: 'naver/splade-v3-distilbert',
                          value: 'naver/splade-v3-distilbert',
                        },
                        {
                          label: 'naver/splade-v3',
                          value: 'naver/splade-v3',
                        },
                        {
                          label: 'naver/splade-v3-lexical',
                          value: 'naver/splade-v3-lexical',
                        },
                      ];
                return (
                  <FormItem className="items-center space-y-0">
                    <div className="flex items-center">
                      <FormLabel
                        tooltip="Sparse model for lexical page retrieval. Select a model or type a custom HuggingFace model ID."
                        className={cn('text-sm whitespace-wrap', {
                          'w-1/4': line === 1,
                        })}
                      >
                        Sparse Model
                      </FormLabel>
                      <div className={cn('w-3/4 text-muted-foreground')}>
                        <FormControl>
                          <SelectWithSearch
                            {...field}
                            options={sparseModelOptions}
                            placeholder={
                              sparseMode === 'minicoil'
                                ? 'Qdrant/minicoil-v1'
                                : 'naver/splade-v3-distilbert'
                            }
                          />
                        </FormControl>
                      </div>
                    </div>
                    <div className="flex pt-1">
                      <div className={line === 1 ? 'w-1/4' : ''}></div>
                      <FormMessage />
                    </div>
                  </FormItem>
                );
              }}
            />
          )}

          <FormField
            control={form.control}
            name={'parser_config.vision_batch_size'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Number of page/image units to encode per vision batch. Lower values reduce peak memory but increase latency. Default: 8."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Vision Batch Size
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={1}
                        max={128}
                        value={field.value ?? ''}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className={line === 1 ? 'w-1/4' : ''}></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_page_dpi'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="DPI used when rendering full-page images for vision retrieval. Lower values reduce memory usage but may reduce visual detail. Default: 144."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Vision Page DPI
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={72}
                        max={300}
                        value={field.value ?? ''}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
                <div className="flex pt-1">
                  <div className={line === 1 ? 'w-1/4' : ''}></div>
                  <FormMessage />
                </div>
              </FormItem>
            )}
          />

          {/* --- Visual RAG Toolkit settings --- */}

          <FormField
            control={form.control}
            name={'parser_config.vision_pool_strategy'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Pooling strategy for compressed vision vectors. Auto selects based on model family (Gaussian for ColQwen, Conv1D for ColPali, Tile Mean for ColSmol, Row Mean for others). Changing requires re-indexing. Default: Auto."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Pool Strategy
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <SelectWithSearch
                        options={[
                          { value: 'auto', label: 'Auto' },
                          { value: 'row_mean', label: 'Row Mean' },
                          { value: 'gaussian', label: 'Gaussian' },
                          { value: 'conv1d', label: 'Conv1D' },
                          { value: 'tile_mean', label: 'Tile Mean' },
                        ]}
                        value={field.value ?? 'auto'}
                        onChange={field.onChange}
                        disabled={hasChunks}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_pool_max_rows'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Maximum number of row vectors after pooling (8-128). Changing requires re-indexing. Default: 32."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Pool Max Rows
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={8}
                        max={128}
                        value={field.value ?? 32}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                        disabled={hasChunks}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_autocrop'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Crop empty whitespace borders from page images before vision encoding. Improves encoder focus on content. Changing requires re-indexing. Default: on."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Autocrop
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Switch
                        checked={field.value ?? true}
                        onCheckedChange={field.onChange}
                        disabled={hasChunks}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_autocrop_threshold'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Variance threshold for empty-region cropping. Higher values are more aggressive (crop more). Only used when Autocrop is enabled. Changing requires re-indexing. Default: 0.95."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Autocrop Threshold
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={0}
                        max={1}
                        step={0.01}
                        value={field.value ?? 0.95}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                        disabled={hasChunks}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_use_toolkit'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Use the Visual RAG Toolkit for model-aware pooling, empty-region cropping, and 3-stage cascade retrieval. Turn off to fall back to built-in row-mean pooling and 2-stage search. Does not require re-indexing. Default: on."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Use Toolkit
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Switch
                        checked={field.value ?? true}
                        onCheckedChange={field.onChange}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_search_stages'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Number of retrieval cascade stages. 2-stage: pooled prefetch then full rerank. 3-stage adds a global ANN prefetch for large collections (100K+ pages). 3-stage requires re-indexing. Default: 2-stage."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Search Stages
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <SelectWithSearch
                        options={[
                          { value: '2', label: '2-stage' },
                          { value: '3', label: '3-stage' },
                        ]}
                        value={String(field.value ?? 2)}
                        onChange={(val) => field.onChange(Number(val))}
                        disabled={hasChunks}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_global_prefetch_k'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Number of candidates from global ANN prefetch (only used with 3-stage search). Larger values improve recall at the cost of latency. Default: 512."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Global Prefetch K
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={64}
                        max={4096}
                        value={field.value ?? 512}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_candidate_k'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Number of candidates for the pooled prefetch stage before full MaxSim rerank. Larger values improve recall at higher latency. Overridable per chat. Default: 128."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Candidate K
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={1}
                        max={4096}
                        value={field.value ?? 128}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_topk'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Number of top vision candidates after full MaxSim rerank. Overridable per chat. Default: 20."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Vision Top-K
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={1}
                        max={200}
                        value={field.value ?? 20}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_sparse_topk'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Number of top sparse lexical candidates from the vision sidecar. Overridable per chat. Default: 24."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Sparse Top-K
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={1}
                        max={200}
                        value={field.value ?? 24}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_rrf_k'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="RRF rank constant. Higher values flatten the score distribution across ranks. Overridable per chat. Default: 60."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    RRF K
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={1}
                        max={1000}
                        value={field.value ?? 60}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_rrf_weights'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Comma-separated RRF weights for text, sparse, and vision branches. Example: '0.25,0.10,0.65'. Weights are normalized. Overridable per chat. Default: 0.25,0.10,0.65."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    RRF Weights
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        value={field.value ?? '0.25,0.10,0.65'}
                        onChange={field.onChange}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_answer_expansion'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Re-read top vision hits through the IMAGE2TEXT model to extract visible text (symbols, labels, captions) and attach it as vision_expansion evidence. Gated by chat-level override. Does not require re-indexing. Default: off."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Answer Expansion
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Switch
                        checked={field.value ?? false}
                        onCheckedChange={field.onChange}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_score_threshold'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Minimum MaxSim score for vision results to be included in RRF fusion. 0 disables filtering. Higher values filter low-confidence matches. Default: 0 (disabled)."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Score Threshold
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={0}
                        max={1}
                        step={0.05}
                        value={field.value ?? 0}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_iou_threshold'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Minimum Intersection-over-Union to accept a parser-detected region as matching the patch focus area. Used only when Snap to Parser Regions is on. Grounding itself can be toggled on/off per chat via the Patch Grounding switch. Default: 0.3."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    IoU Threshold
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={0}
                        max={1}
                        step={0.05}
                        disabled={false}
                        value={field.value ?? 0.3}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_patch_snap'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Replace the patch focus box with the parser region it overlaps (IoU at or above the threshold above), mapped into the page image's pixels. Pages without a recorded coordinate frame are never snapped. Off until a pilot shows it gives better boxes. Default: off."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Snap to Parser Regions
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Switch
                        checked={field.value ?? false}
                        onCheckedChange={field.onChange}
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />

          <FormField
            control={form.control}
            name={'parser_config.vision_patch_percentile'}
            render={({ field }) => (
              <FormItem className="items-center space-y-0">
                <div className="flex items-center">
                  <FormLabel
                    tooltip="Percentile threshold for high-scoring patches. The focus box is the strongest connected block of patches at or above it. Lower values give larger blocks, higher values tighter ones. Default: 90."
                    className={cn('text-sm whitespace-wrap', {
                      'w-1/4': line === 1,
                    })}
                  >
                    Patch Percentile
                  </FormLabel>
                  <div className={cn('w-3/4 text-muted-foreground')}>
                    <FormControl>
                      <Input
                        type="number"
                        min={50}
                        max={99}
                        step={1}
                        disabled={false}
                        value={field.value ?? 90}
                        onChange={(event) =>
                          field.onChange(
                            event.target.value === ''
                              ? undefined
                              : Number(event.target.value),
                          )
                        }
                      />
                    </FormControl>
                  </div>
                </div>
              </FormItem>
            )}
          />
        </>
      )}
    </div>
  );
}

export function EnableTocToggle() {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();

  return (
    <FormField
      control={form.control}
      name={'parser_config.toc_extraction'}
      render={({ field }) => (
        <FormItem className="items-center space-y-0">
          <div className="flex items-center">
            <FormLabel
              tooltip={t('tocExtractionTip')}
              className="text-sm  whitespace-wrap w-1/4"
            >
              {t('tocExtraction')}
            </FormLabel>
            <div className="text-muted-foreground w-3/4">
              <FormControl>
                <Switch
                  checked={field.value}
                  onCheckedChange={field.onChange}
                  data-testid="ds-settings-parser-page-index-switch"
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
  );
}

export function ArtifactEnrichmentToggle({
  disabled,
}: { disabled?: boolean } = {}) {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();

  return (
    <FormField
      control={form.control}
      name={'parser_config.artifact_enrichment_enabled'}
      render={({ field }) => (
        <FormItem className="items-center space-y-0">
          <div className="flex items-center">
            <FormLabel
              tooltip={t('artifactEnrichmentTip')}
              className="text-sm  whitespace-wrap w-1/4"
            >
              {t('artifactEnrichment')}
            </FormLabel>
            <div className="text-muted-foreground w-3/4">
              <FormControl>
                <Switch
                  checked={!!field.value}
                  onCheckedChange={field.onChange}
                  disabled={disabled}
                  data-testid="ds-settings-artifact-enrichment-switch"
                />
              </FormControl>
            </div>
          </div>
          <div className="flex pt-1">
            <div className="w-1/4"></div>
            <div className="w-3/4">
              <FormMessage />
            </div>
          </div>
        </FormItem>
      )}
    />
  );
}

export function HeadingPrefixToggle() {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();
  const enrichment = useWatch({
    control: form.control,
    name: 'parser_config.artifact_enrichment_enabled',
  });

  return (
    <FormField
      control={form.control}
      name={'parser_config.artifact_heading_prefix_enabled'}
      render={({ field }) => (
        <FormItem className="items-center space-y-0">
          <div className="flex items-center">
            <FormLabel
              tooltip={t('headingPrefixTip')}
              className="text-sm  whitespace-wrap w-1/4"
            >
              {t('headingPrefix')}
            </FormLabel>
            <div className="text-muted-foreground w-3/4">
              <FormControl>
                <Switch
                  checked={!!field.value}
                  onCheckedChange={field.onChange}
                  data-testid="ds-settings-heading-prefix-switch"
                />
              </FormControl>
            </div>
          </div>
          <div className="flex pt-1">
            <div className="w-1/4"></div>
            <div className="w-3/4">
              <RunRefusalNote
                code="artifact_heading_prefix"
                shown={refusesArtifactHeadingPrefix(enrichment, field.value)}
              />
              <FormMessage />
            </div>
          </div>
        </FormItem>
      )}
    />
  );
}

// Element grouping (figures/tables) toggle. ON puts the dataset into the artifact-enrichment
// GROUPING mode: chunk_token_num=0 + empty children_delimiter (the backend eligibility gate
// enrichment_ungrouped_by_config), enable_children off, and artifact enrichment forced on. It is
// mutually exclusive with parent-child (a non-empty children_delimiter turns grouping off), so the
// caller greys out the chunk-size / delimiter / children / enrichment knobs while this is on. OFF
// restores the fresh-naive defaults (512 / "\n" / "\n" / enrichment off). Derived state, no new
// persisted flag: checked === (chunk_token_num === 0 && children_delimiter empty). (invariant 147)
export function ElementGroupingToggle({
  disabled,
}: { disabled?: boolean } = {}) {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();
  const chunkNum = form.watch('parser_config.chunk_token_num');
  const childrenDelim = form.watch('parser_config.children_delimiter');
  const layout = form.watch('parser_config.layout_recognize');
  const grouped = isElementGroupingActive(chunkNum, childrenDelim);
  const nonDocling = String(layout ?? '') !== 'Docling';

  const handleToggle = (checked: boolean) => {
    const patch = checked
      ? ELEMENT_GROUPING_ON_PATCH
      : ELEMENT_GROUPING_OFF_PATCH;
    Object.entries(patch).forEach(([key, value]) => {
      form.setValue(`parser_config.${key}`, value, { shouldDirty: true });
    });
  };

  return (
    <FormItem className="items-center space-y-0">
      <div className="flex items-center">
        <FormLabel
          tooltip={t('elementGroupingTip')}
          className="text-sm whitespace-wrap w-1/4"
        >
          {t('elementGrouping')}
        </FormLabel>
        <div className="text-muted-foreground w-3/4">
          <Switch
            checked={grouped}
            onCheckedChange={handleToggle}
            disabled={disabled}
            data-testid="ds-settings-element-grouping-switch"
          />
        </div>
      </div>
      {grouped && nonDocling && (
        <div className="flex pt-1">
          <div className="w-1/4"></div>
          <div className="text-xs text-state-error w-3/4">
            {t('elementGroupingDoclingWarning')}
          </div>
        </div>
      )}
    </FormItem>
  );
}

// §3c residual-VLM adjudicator model picker (P2-3b). Shown ONLY when the enrichment
// toggle is on (the lane is a residual add-on to enrichment). A dedicated IMAGE2TEXT
// picker — the field value IS the gate (empty ⇒ lane off, deterministic P1 only), never
// the tenant default VLM. `allowClear` turns the lane back off without disabling
// enrichment. Binds `parser_config.artifact_enrichment_vlm_model` (round-trips through
// extractParserConfigExt); a per-document override rides the same per-doc parser-config
// precedence as the other vision settings.
export function ArtifactEnrichmentVlmModelItem() {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();
  const ownerTenantId = useOwnerTenantId();
  const enrichmentEnabled = useWatch({
    control: form.control,
    name: 'parser_config.artifact_enrichment_enabled',
  });

  if (!enrichmentEnabled) {
    return null;
  }

  // Same horizontal w-1/4 / w-3/4 row as the toggle and LLMModelItem (this dataset-settings
  // surface is horizontal; the ModelTreeSelectFormField wrapper is stacked for the agent forms).
  return (
    <FormField
      control={form.control}
      name={'parser_config.artifact_enrichment_vlm_model'}
      render={({ field }) => (
        <FormItem className="items-center space-y-0">
          <div className="flex items-center">
            <FormLabel
              tooltip={t('artifactEnrichmentVlmModelTip')}
              className="text-sm whitespace-wrap w-1/4"
            >
              {t('artifactEnrichmentVlmModel')}
            </FormLabel>
            <div className="text-text-secondary w-3/4">
              <FormControl>
                <ModelTreeSelect
                  modelTypes={ModelTypeMap.img2txt_id}
                  value={field.value}
                  onChange={field.onChange}
                  allowClear
                  ownerTenantId={ownerTenantId}
                  testId="ds-settings-artifact-enrichment-vlm-model-select"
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
  );
}

export function EnableAutoGenerateItem() {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();

  return (
    <FormField
      control={form.control}
      name={'enableAutoGenerate'}
      render={({ field }) => (
        <FormItem className="items-center space-y-0">
          <div className="flex items-center">
            <FormLabel
              tooltip={t('enableAutoGenerateTip')}
              className="text-sm  whitespace-wrap w-1/4"
            >
              {t('enableAutoGenerate')}
            </FormLabel>
            <div className="text-muted-foreground w-3/4">
              <FormControl>
                <Switch
                  checked={field.value}
                  onCheckedChange={field.onChange}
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
  );
}

export function ImageContextWindow() {
  const { t } = useTranslate('knowledgeConfiguration');
  const form = useFormContext();

  return (
    <FormField
      control={form.control}
      name="parser_config.image_table_context_window"
      render={({ field }) => (
        <FormItem>
          <FormControl>
            <SliderInputFormField
              {...field}
              label={t('imageTableContextWindow')}
              tooltip={t('imageTableContextWindowTip')}
              defaultValue={0}
              min={0}
              max={256}
              sliderTestId="ds-settings-parser-image-table-context-window-slider"
              numberInputTestId="ds-settings-parser-image-table-context-window-input"
            />
          </FormControl>
          <div className="flex pt-1">
            <div className="w-1/4"></div>
            <FormMessage />
          </div>
        </FormItem>
      )}
    />
  );
}

export function OverlappedPercent() {
  return (
    <SliderInputFormField
      percentage={true}
      name="parser_config.overlapped_percent"
      label={t('knowledgeConfiguration.overlappedPercent')}
      tooltip={t('knowledgeConfiguration.overlappedPercentTip')}
      max={0.3}
      step={0.01}
      sliderTestId="ds-settings-parser-overlapped-percent-slider"
      numberInputTestId="ds-settings-parser-overlapped-percent-input"
    ></SliderInputFormField>
  );
}

export function AutoMetadata({
  type = MetadataType.Setting,
  otherData,
}: {
  type?: MetadataType;
  otherData?: Record<string, any>;
}) {
  // get metadata field
  const location = useLocation();
  const form = useFormContext();
  const datasetContext = useContext(DataSetContext);
  const { knowledgeBase } = useKnowledgeBaseContext();
  const {
    manageMetadataVisible,
    showManageMetadataModal,
    hideManageMetadataModal,
    tableData,
    config: metadataConfig,
  } = useManageMetadata();

  const handleClickOpenMetadata = useCallback(() => {
    const metadata = form.getValues('parser_config.metadata');
    const builtInMetadata = form.getValues('parser_config.built_in_metadata');
    const tableMetaData = util.metaDataSettingJSONToMetaDataTableData(metadata);
    showManageMetadataModal({
      metadata: tableMetaData,
      isCanAdd: true,
      type: type,
      record: otherData,
      builtInMetadata,
      secondTitle: knowledgeBase ? (
        <div className="w-full flex items-center gap-1 text-sm text-text-secondary">
          <RAGFlowAvatar
            avatar={knowledgeBase.avatar}
            name={knowledgeBase.name}
            className="size-8"
          />
          <div className="text-text-primary text-base space-y-1 truncate overflow-hidden">
            {knowledgeBase.name}
          </div>
        </div>
      ) : (
        <></>
      ),
    });
  }, [form, otherData, showManageMetadataModal, knowledgeBase, type]);

  useEffect(() => {
    const locationState = location.state as
      | { openMetadata?: boolean }
      | undefined;
    if (locationState?.openMetadata && !datasetContext?.loading) {
      const timer = setTimeout(() => {
        handleClickOpenMetadata();
        clearTimeout(timer);
      }, 0);
      locationState.openMetadata = false;
      history.replace({ ...location }, locationState);
    }
  }, [location, handleClickOpenMetadata, datasetContext]);

  const autoMetadataField: FormFieldConfig = {
    name: 'parser_config.enable_metadata',
    label: t('knowledgeConfiguration.autoMetadata'),
    type: FormFieldType.Custom,
    horizontal: true,
    defaultValue: true,
    tooltip: t('knowledgeConfiguration.autoMetadataTip'),
    render: (fieldProps: ControllerRenderProps) => (
      <div className="flex items-center justify-between">
        <Button
          type="button"
          variant="ghost"
          onClick={handleClickOpenMetadata}
          data-testid="ds-settings-metadata-open-modal-btn"
        >
          <div className="flex items-center gap-2">
            <Settings />
            {t('knowledgeConfiguration.settings')}
          </div>
        </Button>
        <Switch
          checked={fieldProps.value}
          onCheckedChange={fieldProps.onChange}
          data-testid="ds-settings-metadata-switch"
        />
      </div>
    ),
  };

  const [enableMetadata, metadata, builtInMetadata] = useWatch({
    control: form.control,
    name: [
      'parser_config.enable_metadata',
      'parser_config.metadata',
      'parser_config.built_in_metadata',
    ],
  });

  const handleSaveMetadata = (data?: {
    metadata?: IMetaDataReturnJSONSettings;
    builtInMetadata?: IBuiltInMetadataItem[];
  }) => {
    form.setValue('parser_config.metadata', data?.metadata || []);
    form.setValue(
      'parser_config.built_in_metadata',
      data?.builtInMetadata || [],
    );
    form.setValue('parser_config.enable_metadata', true);
  };
  return (
    <>
      <RenderField field={autoMetadataField} />
      <RunRefusalNote
        code="llm_extras"
        shown={refusesLlmExtras({
          enable_metadata: enableMetadata,
          metadata,
          built_in_metadata: builtInMetadata,
        })}
      />
      {manageMetadataVisible && (
        <ManageMetadataModal
          title={
            metadataConfig.title || (
              <div className="flex flex-col gap-2">
                <div className="text-base font-normal">
                  {t('knowledgeDetails.metadata.metadataGenerationSettings')}
                </div>
                <div className="text-sm text-text-secondary">
                  {t('knowledgeDetails.metadata.changesAffectNewParses')}
                </div>
              </div>
            )
          }
          visible={manageMetadataVisible}
          hideModal={hideManageMetadataModal}
          // selectedRowKeys={selectedRowKeys}
          tableData={tableData}
          isCanAdd={metadataConfig.isCanAdd}
          isDeleteSingleValue={metadataConfig.isDeleteSingleValue}
          type={metadataConfig.type}
          otherData={metadataConfig.record}
          isShowDescription={true}
          isShowValueSwitch={true}
          isVerticalShowValue={false}
          builtInMetadata={metadataConfig.builtInMetadata}
          secondTitle={metadataConfig.secondTitle}
          success={(data?: {
            metadata?: IMetaDataReturnJSONSettings;
            builtInMetadata?: IBuiltInMetadataItem[];
          }) => {
            handleSaveMetadata(data);
          }}
          testId="ds-settings-metadata-modal"
          okButtonTestId="ds-settings-metadata-modal-save-btn"
          addButtonTestId="ds-settings-metadata-add-btn"
          nestedModalTestId="ds-settings-metadata-add-modal"
          nestedModalOkButtonTestId="ds-settings-metadata-add-modal-confirm-btn"
        />
      )}
    </>
  );
}

export function GlobalIndexModelItem() {
  const { t } = useTranslate('knowledgeConfiguration');
  const ownerTenantId = useOwnerTenantId();
  return (
    <LLMModelItem
      isEdit={true}
      name="parser_config.llm_id"
      label={t('globalIndexModel')}
      ownerTenantId={ownerTenantId}
    />
  );
}
