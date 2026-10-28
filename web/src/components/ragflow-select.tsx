import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { forwardRef, ReactNode } from 'react';

export type RAGFlowSelectOptionType = {
  label: ReactNode;
  value: string;
  disabled?: boolean;
};

export type RAGFlowSelectProps = {
  value?: string;
  onChange?: (value: string) => void;
  options?: RAGFlowSelectOptionType[];
  placeholder?: ReactNode;
  disabled?: boolean;
  triggerClassName?: string;
  triggerTestId?: string;
};

/**
 * A controlled single select over flat options, composed from the shared
 * select primitives: the field contract the dataset settings form fields use
 * (`{...field}` spreads value and onChange).
 */
export const RAGFlowSelect = forwardRef<HTMLButtonElement, RAGFlowSelectProps>(
  function RAGFlowSelect(
    {
      value,
      onChange,
      options = [],
      placeholder,
      disabled = false,
      triggerClassName,
      triggerTestId,
    },
    ref,
  ) {
    return (
      <Select value={value} onValueChange={onChange} disabled={disabled}>
        <SelectTrigger
          ref={ref}
          className={triggerClassName}
          data-testid={triggerTestId}
        >
          <SelectValue placeholder={placeholder} />
        </SelectTrigger>
        <SelectContent>
          {options.map((option) => (
            <SelectItem
              key={option.value}
              value={option.value}
              disabled={option.disabled}
            >
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  },
);
