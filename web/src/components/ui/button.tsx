import type { ButtonHTMLAttributes } from "react";

import { cn } from "@/lib/utils";

type ButtonVariant = "primary" | "secondary" | "outline" | "ghost" | "destructive";
type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-primary text-primary-foreground hover:bg-[#0d625c] disabled:bg-primary/40 disabled:text-primary-foreground/85",
  secondary: "bg-secondary text-secondary-foreground hover:bg-muted disabled:opacity-50",
  outline:
    "bg-surface text-foreground border border-border-strong hover:bg-surface-subtle disabled:opacity-50",
  ghost:
    "bg-transparent text-muted-foreground hover:bg-surface-subtle hover:text-foreground disabled:opacity-50",
  destructive: "bg-destructive text-primary-foreground hover:bg-destructive/90 disabled:opacity-50",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-7.5 px-2.5 text-xs",
  md: "h-8.5 px-3.5 text-[13px]",
  lg: "h-10 px-4 text-sm",
};

export function Button({
  className,
  variant = "primary",
  size = "md",
  type = "button",
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex shrink-0 cursor-pointer items-center justify-center gap-1.5 rounded-lg font-medium whitespace-nowrap transition-[transform,background-color,color,border-color,opacity] duration-150 ease-out motion-safe:enabled:active:scale-[0.96] disabled:pointer-events-none [&_svg]:size-3.5 [&_svg]:shrink-0",
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className,
      )}
      {...props}
    />
  );
}
