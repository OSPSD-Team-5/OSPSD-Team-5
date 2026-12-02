import type { InputHTMLAttributes, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";

import { cn } from "@/lib/utils";

/**
 * Unboxed inline text input that reads like native typography at rest and reveals a quiet hairline
 * surface on hover or keyboard focus.
 */
export function InlineTextInput({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "text-foreground placeholder:text-muted-foreground/65 hover:bg-surface-subtle focus:bg-surface focus:border-primary/45 focus:ring-primary/15 -mx-1.5 w-[calc(100%+0.75rem)] rounded-md border border-transparent bg-transparent px-1.5 py-0.5 text-[13.5px] leading-snug transition-[background-color,border-color,box-shadow] duration-150 focus:ring-2 focus:outline-none",
        className,
      )}
      {...props}
    />
  );
}

/**
 * Unboxed multi-line inline title field that wraps long task/milestone names cleanly without
 * clipping, while remaining single-line when short.
 */
export function InlineWrapInput({
  className,
  onKeyDown,
  ...props
}: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      rows={1}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          event.currentTarget.blur();
        }
        onKeyDown?.(event);
      }}
      className={cn(
        "text-foreground placeholder:text-muted-foreground/65 hover:bg-surface-subtle focus:bg-surface focus:border-primary/45 focus:ring-primary/15 -mx-1.5 block w-[calc(100%+0.75rem)] field-sizing-content resize-none overflow-hidden rounded-md border border-transparent bg-transparent px-1.5 py-0.5 text-[13.5px] leading-snug transition-[background-color,border-color,box-shadow] duration-150 focus:ring-2 focus:outline-none",
        className,
      )}
      {...props}
    />
  );
}

/** Unboxed inline select control styled like a quiet metadata chip at rest. */
export function InlineSelect({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      className={cn(
        "text-muted-foreground hover:bg-surface-subtle hover:text-foreground focus:bg-surface focus:border-primary/45 focus:ring-primary/15 cursor-pointer rounded-md border border-transparent bg-transparent px-1.5 py-0.5 text-xs font-medium transition-[background-color,border-color,color] duration-150 focus:ring-2 focus:outline-none",
        className,
      )}
      {...props}
    />
  );
}

/** Unboxed inline date/time control with tabular numerals. */
export function InlineDateInput({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "text-muted-foreground hover:bg-surface-subtle hover:text-foreground focus:bg-surface focus:border-primary/45 focus:ring-primary/15 cursor-pointer rounded-md border border-transparent bg-transparent px-1.5 py-0.5 font-mono text-[11.5px] tabular-nums transition-[background-color,border-color,color] duration-150 focus:ring-2 focus:outline-none",
        className,
      )}
      {...props}
    />
  );
}
