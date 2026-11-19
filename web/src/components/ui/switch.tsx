'use client';

import * as SwitchPrimitives from '@radix-ui/react-switch';
import * as React from 'react';

import { useFormItemControl } from '@/components/ui/form';
import { cn } from '@/lib/utils';

const Switch = React.forwardRef<
  React.ElementRef<typeof SwitchPrimitives.Root>,
  React.ComponentPropsWithoutRef<typeof SwitchPrimitives.Root>
>(({ className, ...props }, ref) => {
  const switchId = React.useId();
  const formItem = useFormItemControl();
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
      // Never take the id `FormControl` injects, like `SelectWithSearch` does.
      // Radix's Slot lets child props win, so this keeps the `FormLabel`
      // (`<label htmlFor>`) from forwarding its clicks to this switch, which
      // would make the whole label row toggle it. A mounted FormLabel still
      // names the switch through `aria-labelledby`. A caller's own id is kept,
      // so its own `<Label htmlFor>` keeps working.
      id={props.id && props.id !== formItem?.controlId ? props.id : switchId}
      aria-labelledby={
        formItem?.labelId && !named
          ? formItem.labelId
          : props['aria-labelledby']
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
