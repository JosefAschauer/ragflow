import fs from 'fs';
import path from 'path';

const graphRagFormSource = fs.readFileSync(
  path.resolve(__dirname, '../components/graph-rag-form-fields.tsx'),
  'utf8',
);
// The page and its form defaults.
const datasetSettingsSource = ['../index.tsx', '../form-defaults.ts']
  .map((file) => fs.readFileSync(path.resolve(__dirname, file), 'utf8'))
  .join('\n');
const englishLocaleSource = fs.readFileSync(
  path.resolve(__dirname, '../../../../../locales/en.ts'),
  'utf8',
);
describe('GraphRAG dataset settings controls', () => {
  it('renders GraphRAG and RAPTOR in the active dataset settings page', () => {
    expect(datasetSettingsSource).toContain('<GraphRagItems');
    expect(datasetSettingsSource).toContain('<RaptorFormFields');
  });
  it('renders the per-KB maximum gleaning passes control with bounded defaults', () => {
    const control = graphRagFormSource.match(
      /<SliderInputFormField\s+name="parser_config\.graphrag\.entity_extract_max_gleanings"[\s\S]*?<\/SliderInputFormField>/,
    );

    expect(control).not.toBeNull();
    expect(control?.[0]).toContain('min={0}');
    expect(control?.[0]).toContain('max={5}');
    expect(control?.[0]).toContain('step={1}');
    expect(control?.[0]).toContain('defaultValue={2}');
    expect(control?.[0]).toContain(
      'numberInputTestId="ds-settings-graph-max-gleanings-input"',
    );
  });

  it('keeps the compatibility default and user-facing copy wired', () => {
    expect(datasetSettingsSource).toMatch(
      /graphrag:\s*\{[\s\S]*?entity_extract_max_gleanings:\s*2,/,
    );
    expect(englishLocaleSource).toContain(
      "graphRagMaxGleanings: 'Maximum gleaning passes'",
    );
    expect(englishLocaleSource).toContain('graphRagMaxGleaningsTip:');
  });

  it('renders an uncapped per-KB extraction RPM input where zero is unlimited', () => {
    const control = graphRagFormSource.match(
      /<FormField\s+control=\{form\.control\}\s+name="parser_config\.graphrag\.entity_extract_max_requests_per_minute"[\s\S]*?\n\s*\/>/,
    );

    expect(control).not.toBeNull();
    expect(control?.[0]).toContain('value={field.value ?? 0}');
    expect(control?.[0]).toContain('min={0}');
    expect(control?.[0]).not.toContain('max={');
    expect(control?.[0]).toContain(
      'data-testid="ds-settings-graph-max-requests-per-minute-input"',
    );
    expect(datasetSettingsSource).toMatch(
      /graphrag:\s*\{[\s\S]*?entity_extract_max_requests_per_minute:\s*0,/,
    );
  });

  it('renders concurrency and actual-context controls independently from RPM', () => {
    const concurrency = graphRagFormSource.match(
      /<FormField\s+control=\{form\.control\}\s+name="parser_config\.graphrag\.entity_extract_max_concurrent_requests"[\s\S]*?\n\s*\/>/,
    );
    const context = graphRagFormSource.match(
      /<FormField\s+control=\{form\.control\}\s+name="parser_config\.graphrag\.entity_extract_context_window_tokens"[\s\S]*?\n\s*\/>/,
    );
    const idleTimeout = graphRagFormSource.match(
      /<FormField\s+control=\{form\.control\}\s+name="parser_config\.graphrag\.build_subgraph_idle_timeout_seconds"[\s\S]*?\n\s*\/>/,
    );

    expect(concurrency).not.toBeNull();
    expect(concurrency?.[0]).toContain('value={field.value ?? 4}');
    expect(concurrency?.[0]).not.toContain('max={');
    expect(context).not.toBeNull();
    expect(context?.[0]).toContain('value={field.value ?? 0}');
    expect(idleTimeout).not.toBeNull();
    expect(idleTimeout?.[0]).toContain('value={field.value ?? 0}');
    expect(idleTimeout?.[0]).toContain('max={86400}');
    expect(datasetSettingsSource).toMatch(
      /graphrag:\s*\{[\s\S]*?entity_extract_max_concurrent_requests:\s*4,/,
    );
    expect(datasetSettingsSource).toMatch(
      /graphrag:\s*\{[\s\S]*?build_subgraph_idle_timeout_seconds:\s*0,/,
    );
  });

  it('labels request concurrency as per-executor-process', () => {
    const tooltip = englishLocaleSource.match(
      /graphRagMaxConcurrentRequestsTip:\s*('|")(.*?)\1,/s,
    );
    expect(tooltip?.[2]).toContain('per-executor-process');
  });

  it('renders every core request setting with compatibility defaults and read-only diagnostics', () => {
    for (const name of [
      'entity_extract_max_completion_tokens',
      'entity_extract_max_prompt_tokens',
      'entity_extract_request_timeout_seconds',
      'entity_extract_stream',
      'entity_extract_max_parallel_documents',
    ]) {
      expect(graphRagFormSource).toContain(
        `name="parser_config.graphrag.${name}"`,
      );
    }
    expect(graphRagFormSource).toContain(
      'data-testid="ds-settings-graph-effective-limits"',
    );
    expect(graphRagFormSource).toContain('MAX_CONCURRENT_CHATS');
    expect(graphRagFormSource).toContain(
      'MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK',
    );
    expect(graphRagFormSource).toContain('deployment_ceilings_scope');
    expect(englishLocaleSource).toContain(
      'Concurrency ceilings apply per executor process, not endpoint-wide.',
    );
    expect(englishLocaleSource).toContain('Per-executor-process ceilings:');
    expect(datasetSettingsSource).toMatch(
      /entity_extract_max_completion_tokens:\s*4096,/,
    );
    expect(datasetSettingsSource).toMatch(
      /entity_extract_max_prompt_tokens:\s*24576,/,
    );
    const completion = graphRagFormSource.match(
      /<FormField\s+control=\{form\.control\}\s+name="parser_config\.graphrag\.entity_extract_max_completion_tokens"[\s\S]*?\n\s*\/>/,
    );
    const prompt = graphRagFormSource.match(
      /<FormField\s+control=\{form\.control\}\s+name="parser_config\.graphrag\.entity_extract_max_prompt_tokens"[\s\S]*?\n\s*\/>/,
    );
    expect(completion?.[0]).toContain('value={field.value ?? 4096}');
    expect(prompt?.[0]).toContain('value={field.value ?? 24576}');
    expect(completion?.[0]).not.toContain('max={');
    expect(prompt?.[0]).not.toContain('max={');
    expect(englishLocaleSource).toContain('0 explicitly enables');
  });

  it('renders profile, dense admission, and description controls with compatible defaults', () => {
    expect(graphRagFormSource).toContain(
      'name="parser_config.graphrag.entity_extract_prompt_profile"',
    );
    expect(graphRagFormSource).toContain(
      'triggerTestId="ds-settings-graph-prompt-profile-select"',
    );
    expect(graphRagFormSource).toContain(
      'name="parser_config.graphrag.entity_extract_pre_admission_split_mode"',
    );
    expect(graphRagFormSource).toContain(
      'name="parser_config.graphrag.entity_extract_dense_source_token_budget"',
    );
    expect(graphRagFormSource).toContain(
      'name="parser_config.graphrag.entity_extract_description_consolidation_mode"',
    );
    expect(datasetSettingsSource).toMatch(
      /entity_extract_prompt_profile:\s*'legacy'/,
    );
    expect(datasetSettingsSource).toMatch(
      /entity_extract_pre_admission_split_mode:\s*'off'/,
    );
    expect(datasetSettingsSource).toMatch(
      /entity_extract_description_consolidation_mode:\s*'llm'/,
    );
    expect(englishLocaleSource).toContain(
      "graphRagPromptProfile: 'Extraction prompt profile'",
    );
    expect(englishLocaleSource).toContain(
      'graphRagDescriptionConsolidationTip:',
    );
  });
});
