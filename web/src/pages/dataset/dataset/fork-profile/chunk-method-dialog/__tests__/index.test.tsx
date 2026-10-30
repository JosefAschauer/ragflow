import fs from 'fs';
import path from 'path';

// Ported from the fork's components/chunk-method-dialog/index.test.tsx; the
// lab composes the OCR override under the layout field with the fork-profile
// OcrOptionsFormField (namePrefix/allowInherit) instead of the fork's
// LayoutRecognizeFormField props.
describe('ChunkMethodDialog vision ingestion settings contract', () => {
  const source = fs.readFileSync(
    path.join(__dirname, '..', 'index.tsx'),
    'utf8',
  );

  it('shows existing file-scoped vision fields from inherited document parser_config', () => {
    expect(source).toContain('parserConfig?.enable_vision_rag');
  });

  it('does not introduce dataset-level vision controls into the per-file dialog', () => {
    const fieldNames = Array.from(
      source.matchAll(/name="parser_config\.(vision_[^"]+)"/g),
      (match) => match[1],
    );

    expect(fieldNames.sort()).toEqual(['vision_batch_size', 'vision_page_dpi']);
  });

  it('surfaces unsupported text-document vision sidecar ingestion instead of fake controls', () => {
    expect(source).toContain('showUnsupportedVisionNotice');
    // The notice uses a template literal so JSX whitespace does not insert a
    // space between "for ." and the file extension.
    expect(source).toContain(
      'Vision RAG sidecar indexing is not available for .${normalizedExtension',
    );
    // Negative assertion: the broken multi-line JSX form must not return.
    expect(source).not.toMatch(
      /Vision RAG sidecar indexing is not available for \.\s*\n\s*\{normalizedExtension/,
    );
    expect(source).toContain('This file type is ingested as');
  });

  it('stores Docling OCR selection as a document override without replacing vision fields', () => {
    expect(source).toContain('namePrefix="parser_config.ocr_override"');
    expect(source).toContain('allowInherit');
    expect(source).toContain("mode: z.enum(['inherit', 'auto', 'explicit'])");
    expect(source).toContain('parserConfig?.enable_vision_rag');
    expect(source).toContain('name="parser_config.vision_batch_size"');
    expect(source).toContain('name="parser_config.vision_page_dpi"');
  });
});
