import { Form } from '@/components/ui/form';
import { TooltipProvider } from '@/components/ui/tooltip';
import { render, screen } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { HeadingPrefixToggle } from '../configuration/common-item';

jest.mock('@/routes', () => ({ Routes: {} }));

/*
 * The heading-prefix re-embed runs inside the enrichment follow-up, so the lab
 * parse run refuses artifact_heading_prefix while the dataset's enrichment is
 * on (vision_sidecar/canonical_plan.py admission); the toggle shows the
 * refusal exactly then.
 */

function Harness({ parserConfig }: { parserConfig: Record<string, unknown> }) {
  const form = useForm({ defaultValues: { parser_config: parserConfig } });
  return (
    <TooltipProvider>
      <Form {...form}>
        <HeadingPrefixToggle />
      </Form>
    </TooltipProvider>
  );
}

const noteId = 'ds-settings-run-refusal-artifact_heading_prefix';

describe('heading-prefix run refusal', () => {
  it('shows the refusal with enrichment and heading prefix on', () => {
    render(
      <Harness
        parserConfig={{
          artifact_enrichment_enabled: true,
          artifact_heading_prefix_enabled: true,
        }}
      />,
    );
    expect(screen.getByTestId(noteId)).toBeInTheDocument();
  });

  it('shows nothing while enrichment is off or the flag is off', () => {
    const { unmount } = render(
      <Harness parserConfig={{ artifact_heading_prefix_enabled: true }} />,
    );
    expect(screen.queryByTestId(noteId)).toBeNull();
    unmount();
    render(<Harness parserConfig={{ artifact_enrichment_enabled: true }} />);
    expect(screen.queryByTestId(noteId)).toBeNull();
  });
});
