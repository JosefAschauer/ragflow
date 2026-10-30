import message from '@/components/ui/message';
import { DocumentApiAction, DocumentKeys } from '@/hooks/document-query-keys';
import i18n from '@/locales/config';
import { extractParserConfigExt } from '@/pages/dataset/setting/fork-profile/request-body';
import {
  ForkDocumentParserBody,
  changeDocumentParser,
} from '@/services/knowledge-service';
import { useMutation, useQueryClient } from '@tanstack/react-query';

/**
 * The PATCH body of a fork-profile document: the chunk method when one is
 * given, the parser config in the fork's top-level/ext split, and the keys to
 * delete from the stored config. Never `pipeline_id`, `parser_id` or
 * `parse_type`: the document route resets the document on a `pipeline_id`
 * key, and fork-profile documents parse with built-in methods only.
 */
export function buildForkDocumentParserBody({
  parserId,
  parserConfig,
  resetKeys,
}: {
  parserId: string;
  parserConfig?: Record<string, any>;
  resetKeys?: string[];
}): ForkDocumentParserBody {
  const body: ForkDocumentParserBody = {};
  if (parserId) {
    body.chunk_method = parserId;
  }
  if (parserConfig) {
    body.parser_config = extractParserConfigExt(parserConfig);
  }
  if (resetKeys && resetKeys.length > 0) {
    body.parser_config_reset_keys = resetKeys;
  }
  return body;
}

/** Port of the fork's useSetDocumentParser for fork-profile documents. */
export const useSetForkDocumentParser = () => {
  const queryClient = useQueryClient();

  const {
    data,
    isPending: loading,
    mutateAsync,
  } = useMutation({
    mutationKey: [DocumentApiAction.SetDocumentParser, 'fork'],
    mutationFn: async ({
      parserId,
      documentId,
      datasetId,
      parserConfig,
      resetKeys,
    }: {
      parserId: string;
      documentId: string;
      datasetId: string;
      parserConfig?: Record<string, any>;
      resetKeys?: string[];
    }) => {
      const { data } = await changeDocumentParser(
        datasetId,
        documentId,
        buildForkDocumentParserBody({ parserId, parserConfig, resetKeys }),
      );
      if (data.code === 0) {
        queryClient.invalidateQueries({
          queryKey: DocumentKeys.all(),
        });

        message.success(i18n.t('message.modified'));
      }
      return data.code;
    },
  });

  return { setForkDocumentParser: mutateAsync, data, loading };
};
