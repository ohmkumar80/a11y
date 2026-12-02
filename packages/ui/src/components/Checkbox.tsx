"use client";

import { Checkbox as AriaCheckbox, type CheckboxProps as AriaCheckboxProps } from "react-aria-components";
import { cn } from "../cn";

export interface CheckboxProps extends Omit<AriaCheckboxProps, "className" | "children"> {
  label: string;
  /** Extra detail shown under the label (part of the accessible name). */
  description?: string;
  /** Keep the label for assistive technology but do not show it (a checkbox in a table row, where the row names it). */
  labelHidden?: boolean;
  className?: string;
}

/** Native checkbox semantics (React Aria). The visible box carries the focus ring because the
 *  real input is visually hidden; state is shown by a check mark, not colour alone. */
export function Checkbox({ label, description, className, labelHidden, ...props }: CheckboxProps) {
  return (
    <AriaCheckbox {...props} className={cn("group flex min-h-11 items-start gap-3 py-1.5", className)}>
      {({ isSelected, isIndeterminate }) => (
        <>
          <span
            aria-hidden="true"
            className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-md border-2 border-fg bg-bg font-bold group-data-[selected]:bg-accent group-data-[selected]:text-accent-fg group-data-[indeterminate]:bg-accent group-data-[indeterminate]:text-accent-fg group-data-[focus-visible]:outline-[3px] group-data-[focus-visible]:outline-offset-2 group-data-[focus-visible]:outline-(--a11y-focus)"
          >
            {isIndeterminate ? "–" : isSelected ? "✓" : ""}
          </span>
          <span className={labelHidden ? "a11y-sr-only" : "flex flex-col"}>
            <span>{label}</span>
            {description && <span className="text-sm text-fg-muted">{description}</span>}
          </span>
        </>
      )}
    </AriaCheckbox>
  );
}
