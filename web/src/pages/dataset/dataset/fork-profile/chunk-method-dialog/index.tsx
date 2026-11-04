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

/*
 * The fork's chunk-method dialog (ragflow_p1 components/chunk-method-dialog)
 * for fork-profile documents. Built-in methods only: no parse-type or
 * pipeline selector, so `pipeline_id` is never a form value. The methods and
 * the shared items come from the fork-profile dataset settings; the parse
 * run's refusals of the dialog's own values are shown under their controls.
 */

import {
  AutoKeywordsFormField,
  AutoQuestionsFormField,
} from '@/components/auto-keywords-form-field';
import { ChildrenDelimiterForm } from '@/components/children-delimiter-form';
import { DelimiterFormField } from '@/components/delimiter-form-field';
import { EntityTypesFormField } from '@/components/entity-types-form-field';
import { ExcelToHtmlFormField } from '@/components/excel-to-html-form-field';
import { LayoutRecognizeFormField } from '@/components/layout-recognize-form-field';
import { MaxTokenNumberFormField } from '@/components/max-token-number-from-field';
import { MinerUOptionsFormField } from '@/components/mineru-options-form-field';
import { ButtonLoading } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { FormLayout } from '@/constants/form';
import { DocumentParserType } from '@/constants/knowledge';
import { useFetchKnowledgeBaseConfiguration } from '@/hooks/use-knowledge-request';
import { IModalProps } from '@/interfaces/common';
import { IParserConfig } from '@/interfaces/database/document';
import { IChangeParserRequestBody } from '@/interfaces/request/document';
import { MetadataType } from '@/pages/dataset/components/metedata/constant';
import { AutoExtrasNote } from '@/pages/dataset/setting/fork-profile/components/auto-extras-note';
import { OcrOptionsFormField } from '@/pages/dataset/setting/fork-profile/components/ocr-options-form-field';
import { RunRefusalNote } from '@/pages/dataset/setting/fork-profile/components/run-refusal-note';
import {
  AutoMetadata,
  ChunkMethodItem,
  ImageContextWindow,
} from '@/pages/dataset/setting/fork-profile/configuration/common-item';
import {
  refusesParentChunks,
  refusesParser,
} from '@/pages/dataset/setting/fork-profile/run-refusals';
import { zodResolver } from '@hookform/resolvers/zod';
import omit from 'lodash/omit';
import { useEffect, useMemo } from 'react';
import { Resolver, useForm, useWatch } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { z } from 'zod';
import { DynamicPageRange } from './dynamic-page-range';
import { useShowAutoKeywords } from './hooks';
import {
  useDefaultParserValues,
  useFillDefaultValueOnMount,
} from './use-default-parser-values';

const FormId = 'ChunkMethodDialogForm';

interface IProps extends IModalProps<IChangeParserRequestBody> {
  loading: boolean;
  parserId: string;
  parserConfig: IParserConfig;
  documentExtension: string;
  documentId: string;
}

const hidePagesChunkMethods = [
  DocumentParserType.Qa,
  DocumentParserType.Table,
  DocumentParserType.Picture,
  DocumentParserType.Resume,
  DocumentParserType.One,
  DocumentParserType.KnowledgeGraph,
];

const visionSidecarExtensions = new Set([
  'pdf',
  'jpg',
  'jpeg',
  'png',
  'tif',
  'tiff',
  'gif',
  'webp',
  'avif',
  'apng',
  'ico',
  'icon',
]);

export function ChunkMethodDialog({
  hideModal,
  onOk,
  parserId,
  documentExtension,
  visible,
  parserConfig,
  loading,
  documentId,
}: IProps) {
  const { t } = useTranslation();

  const { data: knowledgeDetails } = useFetchKnowledgeBaseConfiguration();

  const defaultParserValues = useDefaultParserValues();

  const fillDefaultParserValue = useFillDefaultValueOnMount();

  const FormSchema = z
    .object({
      parser_id: z.string().trim().optional(),
      parser_config: z.object({
        task_page_size: z.coerce.number().optional(),
        vision_batch_size: z.coerce.number().optional(),
        vision_page_dpi: z.coerce.number().optional(),
        layout_recognize: z.string().optional(),
        chunk_token_num: z.coerce.number().optional(),
        delimiter: z.string().optional(),
        enable_children: z.boolean().optional(),
        children_delimiter: z.string().optional(),
        auto_keywords: z.coerce.number().optional(),
        auto_questions: z.coerce.number().optional(),
        html4excel: z.boolean().optional(),
        image_table_context_window: z.coerce.number().optional(),
        mineru_parse_method: z.enum(['auto', 'txt', 'ocr']).optional(),
        mineru_formula_enable: z.boolean().optional(),
        mineru_table_enable: z.boolean().optional(),
        mineru_lang: z.string().optional(),
        ocr_override: z
          .object({
            mode: z.enum(['inherit', 'auto', 'explicit']),
            // Keep persisted custom language tags valid while the selector
            // continues to offer the supported language catalogue.
            languages: z.array(z.string()).max(1),
            scan_policy: z.enum(['auto', 'force', 'never']),
          })
          .refine(
            (value) =>
              value.mode !== 'explicit' || value.languages.length === 1,
            {
              message: 'Choose one OCR language in explicit mode.',
              path: ['languages'],
            },
          )
          .optional(),
        raptor: z
          .object({
            use_raptor: z.boolean().optional(),
            prompt: z.string().optional(),
            max_token: z.coerce.number().optional(),
            threshold: z.coerce.number().optional(),
            max_cluster: z.coerce.number().optional(),
            random_seed: z.coerce.number().optional(),
            scope: z.string().optional(),
            clustering_method: z.enum(['gmm', 'ahc']).optional(),
            tree_builder: z.enum(['raptor', 'psi']).optional(),
          })
          .optional(),
        entity_types: z.array(z.string()).optional(),
        pages: z
          .array(z.object({ from: z.coerce.number(), to: z.coerce.number() }))
          .refine(
            (ranges) =>
              ranges.every(
                (r) =>
                  Number.isInteger(r.from) &&
                  Number.isInteger(r.to) &&
                  r.from >= 1 &&
                  r.from <= r.to,
              ),
            {
              message:
                'page range invalid: from/to must be integers, from >= 1, from <= to',
            },
          )
          .optional(),
        metadata: z.any().optional(),
        built_in_metadata: z
          .array(
            z.object({
              key: z.string().optional(),
              type: z.string().optional(),
            }),
          )
          .optional(),
        enable_metadata: z.boolean().optional(),
      }),
    })
    .superRefine((data, ctx) => {
      if (!data.parser_id) {
        ctx.addIssue({
          path: ['parser_id'],
          message: t('common.pleaseSelect'),
          code: 'custom',
        });
      }
    });

  const form = useForm<z.infer<typeof FormSchema>>({
    resolver: zodResolver(FormSchema) as Resolver<z.infer<typeof FormSchema>>,
    defaultValues: {
      parser_id: parserId || '',
      parser_config: defaultParserValues,
    },
  });

  const layoutRecognize = useWatch({
    name: 'parser_config.layout_recognize',
    control: form.control,
  });

  const selectedTag = useWatch({
    name: 'parser_id',
    control: form.control,
  });
  const [enableChildren, childrenDelimiter] = useWatch({
    name: ['parser_config.enable_children', 'parser_config.children_delimiter'],
    control: form.control,
  });
  const isMineruSelected =
    selectedTag?.toLowerCase().includes('mineru') ||
    layoutRecognize?.toLowerCase?.()?.includes('mineru');

  const normalizedExtension = documentExtension.toLowerCase();
  const isPdf = normalizedExtension === 'pdf';

  const showPages = useMemo(() => {
    return isPdf && hidePagesChunkMethods.every((x) => x !== selectedTag);
  }, [selectedTag, isPdf]);
  // The detail's parser_config is the upstream column; the fork config of a
  // fork-profile dataset is fork_parser_config.
  const visionEnabled = Boolean(
    knowledgeDetails?.fork_parser_config?.enable_vision_rag ||
    parserConfig?.enable_vision_rag,
  );

  const showOne = useMemo(() => {
    return (
      isPdf &&
      hidePagesChunkMethods
        .filter((x) => x !== DocumentParserType.One)
        .every((x) => x !== selectedTag)
    );
  }, [selectedTag, isPdf]);

  const showMaxTokenNumber =
    selectedTag === DocumentParserType.Naive ||
    selectedTag === DocumentParserType.KnowledgeGraph;

  const showEntityTypes = selectedTag === DocumentParserType.KnowledgeGraph;

  const showExcelToHtml =
    selectedTag === DocumentParserType.Naive && documentExtension === 'xlsx';

  const showAutoKeywords = useShowAutoKeywords();

  async function onSubmit(data: z.infer<typeof FormSchema>) {
    const parserConfig = data.parser_config;
    const imageTableContextWindow = Number(
      parserConfig?.image_table_context_window || 0,
    );
    const nextData = {
      parser_id: data.parser_id || '',
      parser_config: {
        ...parserConfig,
        image_table_context_window: imageTableContextWindow,
        image_context_size: imageTableContextWindow,
        table_context_size: imageTableContextWindow,
        // Unset children delimiter if this option is not enabled
        children_delimiter: parserConfig.enable_children
          ? parserConfig.children_delimiter
          : '',
        pages: parserConfig?.pages?.map((x: any) => [x.from, x.to]) ?? [],
      },
    };
    const ret = await onOk?.(nextData);
    if (ret) {
      hideModal?.();
    }
  }

  useEffect(() => {
    if (visible) {
      const pages =
        parserConfig?.pages?.map((x) => ({ from: x[0], to: x[1] })) ?? [];
      form.reset({
        parser_id: parserId || '',
        parser_config: fillDefaultParserValue({
          ...omit(parserConfig, 'pages'),
          pages: pages.length > 0 ? pages : [{ from: 1, to: 100000 }],
          image_table_context_window:
            parserConfig?.image_table_context_window ??
            parserConfig?.image_context_size ??
            parserConfig?.table_context_size,
        }),
      });
    }
  }, [fillDefaultParserValue, form, parserConfig, parserId, visible]);

  const showUnsupportedVisionNotice =
    visionEnabled && !visionSidecarExtensions.has(normalizedExtension);

  return (
    <Dialog open onOpenChange={hideModal}>
      <DialogContent className="max-w-[50vw] text-text-primary">
        <DialogHeader>
          <DialogTitle>{t('knowledgeDetails.chunkMethod')}</DialogTitle>
        </DialogHeader>

        <Form {...form}>
          <form
            onSubmit={form.handleSubmit(onSubmit)}
            className="space-y-6 max-h-[70vh] overflow-auto -mx-6 px-10 py-5"
            id={FormId}
          >
            <div className="space-y-6">
              <ChunkMethodItem name="parser_id" />

              {showUnsupportedVisionNotice && (
                <div
                  role="note"
                  className="rounded-md border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900"
                >
                  <div className="font-medium">
                    {`Vision RAG sidecar indexing is not available for .${normalizedExtension || 'unknown'} files.`}
                  </div>
                  <div className="mt-1 text-amber-800">
                    The current vision indexer renders page/image units only for
                    PDFs and image files. This file type is ingested as text, so
                    PDF-style vision page settings do not apply.
                  </div>
                </div>
              )}

              {showPages && <DynamicPageRange />}

              {showPages && layoutRecognize && (
                <FormField
                  control={form.control}
                  name="parser_config.task_page_size"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel
                        tooltip={t('knowledgeDetails.taskPageSizeTip')}
                      >
                        {t('knowledgeDetails.taskPageSize')}
                      </FormLabel>
                      <FormControl>
                        <Input {...field} type={'number'} min={1} max={128} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              )}

              {showPages && layoutRecognize && visionEnabled && (
                <FormField
                  control={form.control}
                  name="parser_config.vision_batch_size"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel tooltip="Number of page/image units to encode per vision batch. Lower values reduce peak memory but increase latency. Default: 8.">
                        Vision batch size
                      </FormLabel>
                      <FormControl>
                        <Input
                          {...field}
                          type={'number'}
                          min={1}
                          max={128}
                          data-testid="doc-parser-vision-batch-size"
                        />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              )}

              {showPages && layoutRecognize && visionEnabled && (
                <FormField
                  control={form.control}
                  name="parser_config.vision_page_dpi"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel tooltip="DPI used when rendering full-page images for vision retrieval. Lower values reduce memory usage but may reduce visual detail. Default: 144.">
                        Vision page DPI
                      </FormLabel>
                      <FormControl>
                        <Input
                          {...field}
                          type={'number'}
                          min={72}
                          max={300}
                          data-testid="doc-parser-vision-page-dpi"
                        />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              )}
            </div>

            <div className="space-y-6 border-t-0.5 border-border-button pt-6 empty:hidden">
              {showOne && (
                <>
                  <LayoutRecognizeFormField showMineruOptions={false} />
                  <RunRefusalNote
                    code="parser"
                    shown={refusesParser('naive', layoutRecognize)}
                  />
                  <OcrOptionsFormField
                    namePrefix="parser_config.ocr_override"
                    allowInherit
                  />
                  {isMineruSelected && (
                    <MinerUOptionsFormField namePrefix="parser_config" />
                  )}
                </>
              )}

              {showMaxTokenNumber && (
                <>
                  <MaxTokenNumberFormField
                    max={
                      selectedTag === DocumentParserType.KnowledgeGraph
                        ? 8192 * 2
                        : 2048
                    }
                  />
                  <DelimiterFormField />
                  <ChildrenDelimiterForm />
                  <RunRefusalNote
                    code="parent_chunks"
                    shown={refusesParentChunks(
                      enableChildren ? childrenDelimiter : '',
                    )}
                  />
                </>
              )}
            </div>

            <div className="space-y-6 border-t-0.5 border-border-button pt-6 empty:hidden">
              {selectedTag === DocumentParserType.Naive && (
                <ImageContextWindow />
              )}

              {showAutoKeywords(selectedTag) && (
                <>
                  <AutoMetadata
                    type={MetadataType.SingleFileSetting}
                    otherData={{ documentId }}
                  />
                  <AutoKeywordsFormField
                    layout={FormLayout.Horizontal}
                  ></AutoKeywordsFormField>
                  <AutoQuestionsFormField
                    layout={FormLayout.Horizontal}
                  ></AutoQuestionsFormField>
                  <AutoExtrasNote />
                </>
              )}

              {showExcelToHtml && <ExcelToHtmlFormField></ExcelToHtmlFormField>}
            </div>

            <div className="space-y-6 border-t-0.5 border-border-button pt-6 empty:hidden">
              {showEntityTypes && <EntityTypesFormField />}
            </div>
          </form>
        </Form>
        <DialogFooter>
          <ButtonLoading type="submit" form={FormId} loading={loading}>
            {t('common.save')}
          </ButtonLoading>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
