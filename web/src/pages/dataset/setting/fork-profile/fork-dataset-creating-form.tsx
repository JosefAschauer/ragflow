import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { useFetchDefaultModelDictionary } from '@/hooks/use-llm-request';
import { IModalProps } from '@/interfaces/common';
import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { z } from 'zod';
import { EmbeddingModelItem } from '../common-item';
import { ChunkMethodItem } from './configuration/common-item';

// Upstream's create form (pages/datasets/dataset-creating-dialog.tsx) uses the
// same form id, so one Save button in the kind dialog submits either form.
export const DatasetCreatingFormId = 'dataset-creating-form';

// The fork-profile create form: the method is a fork chunk method
// (chunk_method), sent with dataset_kind=fork.
export function ForkDatasetCreatingForm({
  onOk,
  initialValues,
}: IModalProps<any>) {
  const { t } = useTranslation();
  const defaultModelDictionary = useFetchDefaultModelDictionary(true);

  const FormSchema = z.object({
    name: z
      .string()
      .min(1, {
        message: t('knowledgeList.namePlaceholder'),
      })
      .trim(),
    embedding_model: z
      .string()
      .min(1, {
        message: t('knowledgeConfiguration.embeddingModelPlaceholder'),
      })
      .trim(),
    chunk_method: z
      .string()
      .trim()
      .min(1, { message: t('knowledgeList.parserRequired') }),
  });

  const form = useForm<z.infer<typeof FormSchema>>({
    resolver: zodResolver(FormSchema),
    defaultValues: {
      name: initialValues?.name ?? '',
      chunk_method: '',
      embedding_model: defaultModelDictionary?.embd_id,
    },
  });

  function onSubmit(data: z.infer<typeof FormSchema>) {
    onOk?.(data);
  }

  // Backfill the default embedding model once the async query resolves, but
  // never overwrite a model the user has already picked.
  useEffect(() => {
    if (defaultModelDictionary?.embd_id && !form.getValues('embedding_model')) {
      form.setValue('embedding_model', defaultModelDictionary.embd_id);
    }
  }, [defaultModelDictionary, form]);

  return (
    <Form {...form}>
      <form
        onSubmit={form.handleSubmit(onSubmit, (errors) => {
          console.warn(errors);
        })}
        className="space-y-6"
        id={DatasetCreatingFormId}
      >
        <FormField
          control={form.control}
          name="name"
          render={({ field }) => (
            <FormItem className="space-y-1">
              <FormLabel required>{t('knowledgeList.name')}</FormLabel>
              <FormControl>
                <Input
                  placeholder={t('knowledgeList.namePlaceholder')}
                  {...field}
                />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />

        <EmbeddingModelItem line={2} isEdit={false} />
        <ChunkMethodItem line={2} name="chunk_method" />
      </form>
    </Form>
  );
}
