import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

type AlertTone = "neutral" | "success" | "warning" | "destructive";

export interface AlertProps {
  tone?: AlertTone;
  title: string;
  description?: string;
  action?: ReactNode;
  children?: ReactNode;
  className?: string;
}

const TONE_CLASSES: Record<AlertTone, string> = {
  neutral: "bg-surface-subtle text-foreground ring-border",
  success: "bg-success-surface text-foreground ring-success/25",
  warning: "bg-warning-surface text-foreground ring-warning/30",
  destructive: "bg-destructive-surface text-foreground ring-destructive/25",
};

const TITLE_CLASSES: Record<AlertTone, string> = {
  neutral: "text-foreground",
  success: "text-success",
  warning: "text-warning",
  destructive: "text-destructive",
};

export function Alert({
  tone = "neutral",
  title,
  description,
  action,
  children,
  className,
}: AlertProps) {
  return (
    <div
      role={tone === "destructive" ? "alert" : "status"}
      className={cn("flex flex-col gap-2 rounded-xl p-4 ring-1", TONE_CLASSES[tone], className)}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className={cn("text-sm font-semibold", TITLE_CLASSES[tone])}>{title}</p>
          {description ? <p className="text-muted-foreground text-sm">{description}</p> : null}
        </div>
        {action ? <div className="shrink-0">{action}</div> : null}
      </div>
      {children}
    </div>
  );
}
