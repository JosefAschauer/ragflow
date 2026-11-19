import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
} from '@/components/ui/form';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { fireEvent, render, screen } from '@testing-library/react';
import { useForm } from 'react-hook-form';

// RC-204: one pin per context × naming input of the Switch id/label wiring.

function InForm({
  ariaLabel,
  withFormLabel = true,
  id,
}: {
  ariaLabel?: string;
  withFormLabel?: boolean;
  id?: string;
}) {
  const form = useForm({ defaultValues: { flag: false } });
  return (
    <Form {...form}>
      <FormField
        control={form.control}
        name="flag"
        render={({ field }) => (
          <FormItem>
            {withFormLabel && <FormLabel>Form label</FormLabel>}
            <FormControl>
              <Switch
                id={id}
                aria-label={ariaLabel}
                checked={field.value}
                onCheckedChange={field.onChange}
              />
            </FormControl>
            {id && <Label htmlFor={id}>Own label</Label>}
          </FormItem>
        )}
      />
    </Form>
  );
}

describe('Switch labelling (RC-204)', () => {
  it('outside a form item keeps the caller id, so its Label names and toggles it', () => {
    render(
      <>
        <Switch id="allow-true" />
        <Label htmlFor="allow-true">Allow true</Label>
      </>,
    );
    const el = screen.getByRole('switch', { name: 'Allow true' });
    expect(el).toHaveAttribute('id', 'allow-true');
    fireEvent.click(screen.getByText('Allow true'));
    expect(el).toHaveAttribute('data-state', 'checked');
  });

  it('outside a form item without an id still renders an id', () => {
    render(<Switch aria-label="Bare" />);
    expect(screen.getByRole('switch', { name: 'Bare' }).id).not.toBe('');
  });

  it('inside a form item is named by the FormLabel but not toggled by it', () => {
    render(<InForm />);
    const el = screen.getByRole('switch', { name: 'Form label' });
    fireEvent.click(screen.getByText('Form label'));
    expect(el).toHaveAttribute('data-state', 'unchecked');
  });

  it('inside a form item without a FormLabel has no dangling aria-labelledby (review F1)', () => {
    render(<InForm withFormLabel={false} />);
    expect(screen.getByRole('switch')).not.toHaveAttribute('aria-labelledby');
  });

  it('inside a form item keeps a caller id, so its own Label toggles it (review F2)', () => {
    render(<InForm withFormLabel={false} id="airplane-mode" />);
    const el = screen.getByRole('switch', { name: 'Own label' });
    expect(el).toHaveAttribute('id', 'airplane-mode');
    fireEvent.click(screen.getByText('Own label'));
    expect(el).toHaveAttribute('data-state', 'checked');
  });

  it('inside a form item keeps a caller aria-label', () => {
    render(<InForm ariaLabel="Own name" />);
    expect(
      screen.getByRole('switch', { name: 'Own name' }),
    ).toBeInTheDocument();
  });
});
