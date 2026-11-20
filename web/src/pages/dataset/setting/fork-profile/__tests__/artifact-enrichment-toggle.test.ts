import fs from 'fs';
import path from 'path';

const commonItemSource = fs.readFileSync(
  path.resolve(__dirname, '../configuration/common-item.tsx'),
  'utf8',
);
const naiveSource = fs.readFileSync(
  path.resolve(__dirname, '../configuration/naive.tsx'),
  'utf8',
);
const enLocaleSource = fs.readFileSync(
  path.resolve(__dirname, '../../../../../locales/en.ts'),
  'utf8',
);
// The form's default values (what the "no default false" pins guard).
const indexSource = fs.readFileSync(
  path.resolve(__dirname, '../form-defaults.ts'),
  'utf8',
);
const formSchemaSource = fs.readFileSync(
  path.resolve(__dirname, '../form-schema.ts'),
  'utf8',
);
const parserConfigUtilsSource = fs.readFileSync(
  path.resolve(__dirname, '../request-body.ts'),
  'utf8',
);
const ToggleElementPattern = /<ArtifactEnrichmentToggle(\s[^>]*)?\/>/;

// The source of one export, from its declaration up to the next export's.
// Both markers must exist and be ordered: a missing marker makes indexOf -1,
// and slice(start, -1) would silently run to the end of the file.
const exportBlock = (start: string, end: string) => {
  const from = commonItemSource.indexOf(start);
  const to = commonItemSource.indexOf(end);
  if (from < 0 || to <= from) {
    throw new Error(
      `export block markers not found in order: ${start} .. ${end}`,
    );
  }
  return commonItemSource.slice(from, to);
};

describe('artifact enrichment enable toggle (rf-web-gui)', () => {
  it('defines a toggle bound to parser_config.artifact_enrichment_enabled', () => {
    expect(commonItemSource).toContain(
      'export function ArtifactEnrichmentToggle',
    );
    expect(commonItemSource).toContain(
      "name={'parser_config.artifact_enrichment_enabled'}",
    );
  });

  it('keeps the Radix Switch controlled with !!field.value (display-only)', () => {
    const block = exportBlock(
      'export function ArtifactEnrichmentToggle',
      'export function HeadingPrefixToggle',
    );
    expect(block).toContain('checked={!!field.value}');
  });

  it('does NOT persist a default false — the real exclude_if anti-leak guards (invariant 117)', () => {
    // The load-bearing guard is NOT the Switch coercion (display-only) but the
    // save path: an untouched gate must round-trip as ABSENT. So the form
    // defaultValues must not seed the key (contrast enable_vision_rag: false),
    // and the schema must be nullish with no .default(false).
    expect(indexSource).not.toContain('artifact_enrichment_enabled');
    expect(formSchemaSource).toContain(
      'artifact_enrichment_enabled: z.boolean().nullish()',
    );
    expect(formSchemaSource).not.toContain(
      'artifact_enrichment_enabled: z.boolean().default',
    );
  });

  it('is imported and rendered in the naive parser configuration', () => {
    expect(naiveSource).toContain('ArtifactEnrichmentToggle');
    // Rendered with or without props (the Element-grouping toggle passes `disabled`).
    expect(naiveSource.search(ToggleElementPattern)).toBeGreaterThanOrEqual(0);
  });

  it('has an English label + tooltip', () => {
    expect(enLocaleSource).toContain('artifactEnrichment:');
    expect(enLocaleSource).toContain('artifactEnrichmentTip:');
  });
});

describe('artifact enrichment VLM model picker (P2-3b, rf-web-gui)', () => {
  const pickerBlock = exportBlock(
    'export function ArtifactEnrichmentVlmModelItem',
    'export function ImageContextWindow',
  );

  it('defines a picker bound to parser_config.artifact_enrichment_vlm_model', () => {
    expect(commonItemSource).toContain(
      'export function ArtifactEnrichmentVlmModelItem',
    );
    expect(pickerBlock).toContain(
      "name={'parser_config.artifact_enrichment_vlm_model'}",
    );
  });

  it('filters to IMAGE2TEXT models and allows clearing (empty = lane off)', () => {
    expect(pickerBlock).toContain('modelTypes={ModelTypeMap.img2txt_id}');
    expect(pickerBlock).toContain('allowClear');
  });

  it('renders ONLY when the enrichment toggle is on (the residual lane is an add-on)', () => {
    // The gate is watched, and the picker collapses to null when enrichment is off —
    // it must never surface as a standalone control.
    expect(pickerBlock).toContain(
      "name: 'parser_config.artifact_enrichment_enabled'",
    );
    expect(pickerBlock).toContain('if (!enrichmentEnabled)');
    expect(pickerBlock).toContain('return null');
  });

  it('is imported and rendered after the toggle in the naive configuration', () => {
    expect(naiveSource).toContain('ArtifactEnrichmentVlmModelItem');
    expect(naiveSource).toContain('<ArtifactEnrichmentVlmModelItem />');
    // The toggle must be FOUND (a -1 index would pass `toBeLessThan` vacuously).
    const toggleIndex = naiveSource.search(ToggleElementPattern);
    expect(toggleIndex).toBeGreaterThanOrEqual(0);
    expect(toggleIndex).toBeLessThan(
      naiveSource.indexOf('<ArtifactEnrichmentVlmModelItem />'),
    );
  });

  it('declares the field as a nullish string in the form schema', () => {
    expect(formSchemaSource).toContain(
      'artifact_enrichment_vlm_model: z.string().nullish()',
    );
  });

  it('round-trips the field through extractParserConfigExt (survives the save whitelist)', () => {
    // The whitelist rebuild drops any key it does not name in BOTH the destructure and
    // the return — a field missing here never reaches the backend ParserConfig.
    const occurrences =
      parserConfigUtilsSource.split('artifact_enrichment_vlm_model').length - 1;
    expect(occurrences).toBeGreaterThanOrEqual(2);
  });

  it('has an English label + tooltip', () => {
    expect(enLocaleSource).toContain('artifactEnrichmentVlmModel:');
    expect(enLocaleSource).toContain('artifactEnrichmentVlmModelTip:');
  });
});

describe('heading-prefix toggle (P3, rf-web-gui)', () => {
  it('defines a toggle bound to parser_config.artifact_heading_prefix_enabled', () => {
    expect(commonItemSource).toContain('export function HeadingPrefixToggle');
    expect(commonItemSource).toContain(
      "name={'parser_config.artifact_heading_prefix_enabled'}",
    );
  });

  it('does NOT persist a default false — nullish schema, not seeded in defaults', () => {
    expect(indexSource).not.toContain('artifact_heading_prefix_enabled');
    expect(formSchemaSource).toContain(
      'artifact_heading_prefix_enabled: z.boolean().nullish()',
    );
    expect(formSchemaSource).not.toContain(
      'artifact_heading_prefix_enabled: z.boolean().default',
    );
  });

  it('round-trips through extractParserConfigExt (survives the save whitelist)', () => {
    const occurrences =
      parserConfigUtilsSource.split('artifact_heading_prefix_enabled').length -
      1;
    expect(occurrences).toBeGreaterThanOrEqual(2);
  });

  it('is imported and rendered in the naive configuration', () => {
    expect(naiveSource).toContain('HeadingPrefixToggle');
    expect(naiveSource).toContain('<HeadingPrefixToggle />');
  });

  it('has an English label + tooltip', () => {
    expect(enLocaleSource).toContain('headingPrefix:');
    expect(enLocaleSource).toContain('headingPrefixTip:');
  });
});
