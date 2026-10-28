import { LayoutRecognizeFormField } from '@/components/layout-recognize-form-field';
import { ComponentProps } from 'react';
import { useFormContext, useWatch } from 'react-hook-form';
import { refusesParser } from '../run-refusals';
import { OcrOptionsFormField } from './ocr-options-form-field';
import { RunRefusalNote } from './run-refusal-note';

/**
 * The layout parser with the fork's OCR options under it, and the parse
 * run's refusal of a layout other than DeepDOC or Docling.
 */
export function ForkLayoutRecognizeFormField(
  props: ComponentProps<typeof LayoutRecognizeFormField>,
) {
  const form = useFormContext();
  const layout = useWatch({
    control: form.control,
    name: props.name ?? 'parser_config.layout_recognize',
  });
  return (
    <>
      <LayoutRecognizeFormField {...props} />
      <RunRefusalNote code="parser" shown={refusesParser('naive', layout)} />
      <OcrOptionsFormField layoutName={props.name} />
    </>
  );
}
