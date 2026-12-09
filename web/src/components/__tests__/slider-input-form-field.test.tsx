import { Form } from '@/components/ui/form';
import { TooltipProvider } from '@/components/ui/tooltip';
import { render, screen } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { SliderInputFormField } from '../slider-input-form-field';

/*
 * The slider and its number input are disabled by either source: the form's
 * own disabled state (react-hook-form `disabled`, which reaches the field) or
 * the component's `disabled` prop.
 */

// jsdom lacks the layout observer the slider primitive uses.
class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopResizeObserver as never;

function Harness({
  formDisabled = false,
  disabled,
}: {
  formDisabled?: boolean;
  disabled?: boolean;
}) {
  const form = useForm({
    defaultValues: { size: 128 },
    disabled: formDisabled,
  });
  return (
    <TooltipProvider>
      <Form {...form}>
        <SliderInputFormField
          name="size"
          label="Size"
          max={512}
          sliderTestId="size-slider"
          numberInputTestId="size-input"
          disabled={disabled}
        />
      </Form>
    </TooltipProvider>
  );
}

const slider = () => screen.getByTestId('size-slider');
const numberInput = () => screen.getByTestId('size-input');

describe('SliderInputFormField disabled', () => {
  it('leaves both controls enabled without a disabled source', () => {
    render(<Harness />);

    expect(slider()).not.toHaveAttribute('data-disabled');
    expect(numberInput()).toBeEnabled();
  });

  it('disables the slider when the form is disabled', () => {
    render(<Harness formDisabled />);

    expect(slider()).toHaveAttribute('data-disabled');
  });

  it('disables the number input when the form is disabled', () => {
    render(<Harness formDisabled />);

    expect(numberInput()).toBeDisabled();
  });

  it('disables the slider through the disabled prop', () => {
    render(<Harness disabled />);

    expect(slider()).toHaveAttribute('data-disabled');
  });

  it('disables the number input through the disabled prop', () => {
    render(<Harness disabled />);

    expect(numberInput()).toBeDisabled();
  });
});
