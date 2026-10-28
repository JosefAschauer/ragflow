import { ParseType } from '@/constants/knowledge';

import { useFetchKnowledgeBaseConfiguration } from '@/hooks/use-knowledge-request';
import type { IDataset } from '@/interfaces/database/dataset';
import { checkEmbedding } from '@/services/knowledge-service';
import { pick } from 'lodash';
import { useCallback, useEffect } from 'react';
import { DeepPartial, UseFormReturn } from 'react-hook-form';
import { useParams, useSearchParams } from 'react-router';
import { z } from 'zod';
import { useForkChunkMethodOptions } from './chunk-methods';
import { formSchema } from './form-schema';

// The value that does not need to be displayed in the analysis method Select
const HiddenFields = ['email', 'picture', 'audio', 'resume'];

type DatasetSettingsFormValues = z.infer<typeof formSchema>;
type DatasetSettingsDetail = Partial<IDataset>;

export const buildDatasetSettingFormValues = (
  knowledgeDetails: DatasetSettingsDetail,
  defaultParserConfig?: DeepPartial<DatasetSettingsFormValues['parser_config']>,
) => {
  // The form edits the fork config (fork_parser_config); parser_config is
  // the upstream column of the same dataset.
  const forkConfig = knowledgeDetails.fork_parser_config;
  const parser_config = {
    ...defaultParserConfig,
    ...forkConfig,
    raptor: {
      ...defaultParserConfig?.raptor,
      ...forkConfig?.raptor,
      use_raptor: true,
    },
    graphrag: {
      ...defaultParserConfig?.graphrag,
      ...forkConfig?.graphrag,
      use_graphrag: true,
    },
  };
  return {
    ...pick({ ...knowledgeDetails, parser_config }, [
      'description',
      'name',
      'permission',
      'language',
      'parser_config',
      'connectors',
      'pagerank',
      'avatar',
    ]),
    embedding_model: knowledgeDetails.embedding_model ?? '',
    chunk_method: knowledgeDetails.chunk_method,
    // Fork-profile datasets parse with built-in methods only (the lab
    // refuses pipelines on them).
    parse_type: ParseType.BuiltIn,
    pipeline_id: '',
  } as DatasetSettingsFormValues;
};

export function useSelectChunkMethodList() {
  const parserList = useForkChunkMethodOptions();

  return parserList.filter((x) => !HiddenFields.some((y) => y === x.value));
}

export function useHasParsedDocument(isEdit?: boolean) {
  const { data: knowledgeDetails } = useFetchKnowledgeBaseConfiguration({
    isEdit,
  });
  return knowledgeDetails.chunk_count > 0;
}

export const useFetchKnowledgeConfigurationOnMount = (
  form: UseFormReturn<z.infer<typeof formSchema>>,
) => {
  const { data: knowledgeDetails, loading } =
    useFetchKnowledgeBaseConfiguration();

  useEffect(() => {
    if (!knowledgeDetails?.id) return;
    form.reset(
      buildDatasetSettingFormValues(
        knowledgeDetails,
        form.formState?.defaultValues?.parser_config,
      ),
    );
  }, [form, knowledgeDetails]);

  return { knowledgeDetails, loading };
};

export const useHandleKbEmbedding = () => {
  const { id } = useParams();
  const [searchParams] = useSearchParams();
  const knowledgeBaseId = searchParams.get('id') || id;
  const handleChange = useCallback(
    async ({ embed_id }: { embed_id: string }) => {
      const res = await checkEmbedding(knowledgeBaseId || '', {
        embd_id: embed_id,
      });
      return res.data;
    },
    [knowledgeBaseId],
  );
  return {
    handleChange,
  };
};
