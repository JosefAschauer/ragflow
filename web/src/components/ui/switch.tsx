'use client';

import * as SwitchPrimitives from '@radix-ui/react-switch';
import * as React from 'react';

import { useFormItemLabelId } from '@/components/ui/form';
import { cn } from '@/lib/utils';

const Switch = React.forwardRef<
  React.ElementRef<typeof SwitchPrimitives.Root>,
  React.ComponentPropsWithoutRef<typeof SwitchPrimitives.Root>
>(({ className, ...props }, ref) => {
  const switchId = React.useId();
  const formLabelId = useFormItemLabelId();
  const named = props['aria-label'] != null || props['aria-labelledby'] != null;

  return (
    <SwitchPrimitives.Root
      className={cn(
        'group/switch inline-flex h-4 w-7 shrink-0 cursor-pointer items-center rounded-full',
        'border-2 border-transparent overflow-hidden transition-colors',
        'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary',
        'disabled:cursor-not-allowed disabled:opacity-50',
        'data-[state=checked]:bg-accent-primary data-[state=unchecked]:bg-text-sub-title',
        className,
      )}
      {...props}
      // Inside a FormItem, own the switch id, like `SelectWithSearch` does.
      // Radix's Slot lets child props win, so this keeps shadcn's `FormControl`
      // from putting the form item id here — otherwise the `FormLabel`
      // (`<label htmlFor>`) would forward its clicks to this switch, making the
      // whole label row toggle it. The label still names the switch through
      // `aria-labelledby`. Outside a FormItem a caller's id is kept, so its own
      // `<Label htmlFor>` keeps working.
      id={formLabelId ? switchId : (props.id ?? switchId)}
      aria-labelledby={
        formLabelId && !named ? formLabelId : props['aria-labelledby']
      }
      ref={ref}
    >
      <SwitchPrimitives.Thumb
        className="
        pointer-events-none block w-3 h-3 rounded-full bg-white shadow-lg ring-0 transition-all ease-out
        group-hover/switch:w-4 group-focus-visible/switch:w-4
        data-[state=checked]:translate-x-3 data-[state=unchecked]:translate-x-0
        group-hover/switch:data-[state=checked]:translate-x-2 group-focus-visible/switch:data-[state=checked]:translate-x-2
      "
      />
    </SwitchPrimitives.Root>
  );
});
Switch.displayName = SwitchPrimitives.Root.displayName;

export { Switch };
