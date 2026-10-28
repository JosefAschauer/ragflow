import { useFormContext, useWatch } from 'react-hook-form';
import { refusesLlmExtras } from '../run-refusals';
import { RunRefusalNote } from './run-refusal-note';

/** The parse run's llm_extras refusal of auto keywords or questions. */
export function AutoExtrasNote() {
  const form = useFormContext();
  const [autoKeywords, autoQuestions] = useWatch({
    control: form.control,
    name: ['parser_config.auto_keywords', 'parser_config.auto_questions'],
  });
  return (
    <RunRefusalNote
      code="llm_extras"
      shown={refusesLlmExtras({
        auto_keywords: autoKeywords,
        auto_questions: autoQuestions,
      })}
    />
  );
}
