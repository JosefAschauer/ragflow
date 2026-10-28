import { listSymbolMaps } from '@/services/knowledge-service';
import { useQuery } from '@tanstack/react-query';

export const SymbolMapKeys = {
  all: () => ['symbolMaps'] as const,
};

// The symbol map names the dataset's symbol_domain can select
// (GET /api/v1/symbol_maps).
export function useSymbolMaps() {
  const { data, isLoading } = useQuery<string[]>({
    queryKey: SymbolMapKeys.all(),
    queryFn: async () => {
      const { data } = await listSymbolMaps();
      return data?.data ?? [];
    },
  });
  return { symbolMaps: data ?? [], loading: isLoading };
}
