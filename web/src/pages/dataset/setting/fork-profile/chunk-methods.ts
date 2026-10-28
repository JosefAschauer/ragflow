import { useFetchTenantInfo } from '@/hooks/use-user-setting-request';
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

export const ForkChunkMethods = [
  'naive',
  'qa',
  'resume',
  'manual',
  'table',
  'paper',
  'book',
  'laws',
  'presentation',
  'picture',
  'one',
  'audio',
  'email',
  'tag',
] as const;

/**
 * The chunk methods of a fork-profile dataset, in the fork's vocabulary: the
 * tenant's `parser_ids` (`value:label` pairs) when it lists any, else the
 * static list. Builtin pipeline ids (`general`, …) are never offered.
 */
export function useForkChunkMethodOptions() {
  const { t } = useTranslation();
  const { data: tenantInfo } = useFetchTenantInfo();

  return useMemo(() => {
    const pairs = (tenantInfo?.parser_ids ?? '')
      .split(',')
      .filter((x) => x.trim() !== '');
    if (pairs.length === 0) {
      return ForkChunkMethods.map((value) => ({
        value,
        label: t(`knowledgeConfiguration.parserLabel.${value}`),
      }));
    }
    return pairs.map((pair) => {
      const [value, label] = pair.split(':');
      return { value, label };
    });
  }, [tenantInfo, t]);
}
