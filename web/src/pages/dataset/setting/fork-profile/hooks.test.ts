import { ParseType } from '@/constants/knowledge';
import { buildDatasetSettingFormValues } from './hooks';

jest.mock('@/routes', () => ({ Routes: {} }));

const defaultParserConfig = {
  layout_recognize: 'DeepDOC',
  chunk_token_num: 256,
  delimiter: '\n',
  enable_children: false,
  children_delimiter: '\n',
  html4excel: false,
  raptor: { prompt: 'default raptor prompt' },
  graphrag: { entity_types: ['organization'] },
} as any;

describe('dataset setting form value mapping', () => {
  it('loads the fork config and the fork method, not the upstream column', () => {
    const values = buildDatasetSettingFormValues(
      {
        id: 'kb-1',
        name: 'Vision KB',
        embedding_model: 'bge-large@BAAI',
        chunk_method: 'book',
        parser_id: 'general',
        parser_config: {
          File: { setups: {} },
          'Parser:Docling': { setups: {} },
        } as any,
        fork_parser_config: {
          chunk_token_num: 512,
          enable_vision_rag: true,
          raptor: { prompt: 'custom raptor prompt' },
          graphrag: { entity_types: ['person'] },
        } as any,
      },
      defaultParserConfig,
    );

    expect(values.embedding_model).toBe('bge-large@BAAI');
    expect(values.chunk_method).toBe('book');
    expect(values.parse_type).toBe(ParseType.BuiltIn);
    expect(values.pipeline_id).toBe('');
    expect(values.parser_config?.chunk_token_num).toBe(512);
    expect(values.parser_config?.enable_vision_rag).toBe(true);
    expect(values.parser_config?.raptor?.use_raptor).toBe(true);
    expect(values.parser_config?.raptor?.prompt).toBe('custom raptor prompt');
    expect(values.parser_config?.graphrag?.use_graphrag).toBe(true);
    expect(values.parser_config?.graphrag?.entity_types).toEqual(['person']);
    expect(values.parser_config).not.toHaveProperty('File');
    expect(values.parser_config).not.toHaveProperty(['Parser:Docling']);
  });
});
