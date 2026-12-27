"use client";

import { cn } from "cn";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

interface Props<T extends string> {
  label: string;
  options: readonly { value: T; label: string; className?: string }[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
}

/** One of a few options, always all visible. */
export function Choice<T extends string>({ label, options, value, onChange, className }: Props<T>) {
  return (
    <ToggleGroup
      aria-label={label}
      size="sm"
      spacing={0}
      value={[value]}
      // Pressing the chosen option again would leave nothing chosen, so that is ignored.
      onValueChange={(next) => next[0] && onChange(next[0] as T)}
      className={cn("bg-raised rounded-md p-0.5", className)}
    >
      {options.map((option) => (
        <ToggleGroupItem
          key={option.value}
          value={option.value}
          className={cn(
            "text-muted-foreground aria-pressed:bg-accent aria-pressed:text-foreground flex-1 rounded-sm!",
            option.className,
          )}
        >
          {option.label}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}
