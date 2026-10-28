import { useFormContext, useWatch } from 'react-hook-form';
import { refusesParentChunks } from '../run-refusals';
import { RunRefusalNote } from './run-refusal-note';

/** The parse run's parent_chunks refusal of a non-empty child delimiter. */
export function ParentChunksNote() {
  const form = useFormContext();
  const childrenDelimiter = useWatch({
    control: form.control,
    name: 'parser_config.children_delimiter',
  });
  return (
    <RunRefusalNote
      code="parent_chunks"
      shown={refusesParentChunks(childrenDelimiter)}
    />
  );
}
