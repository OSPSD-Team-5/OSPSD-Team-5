import { Dialog as BaseDialog } from "@base-ui/react/dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";

export interface ConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel: string;
  confirmTone?: "primary" | "destructive";
  busy?: boolean;
  onConfirm: () => void;
  children?: ReactNode;
}

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  confirmTone = "primary",
  busy = false,
  onConfirm,
  children,
}: ConfirmDialogProps) {
  return (
    <BaseDialog.Root open={open} onOpenChange={onOpenChange}>
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className="bg-foreground/25 fixed inset-0 z-40 backdrop-blur-[2px] transition-opacity duration-150" />
        <BaseDialog.Popup className="shadow-dialog bg-surface text-foreground fixed top-1/2 left-1/2 z-50 flex w-[min(92vw,28rem)] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 rounded-2xl p-6">
          <div className="flex items-start justify-between gap-3">
            <div className="flex flex-col gap-1">
              <BaseDialog.Title className="text-foreground text-base font-semibold">
                {title}
              </BaseDialog.Title>
              <BaseDialog.Description className="text-muted-foreground text-sm">
                {description}
              </BaseDialog.Description>
            </div>
            <BaseDialog.Close
              render={
                <Button variant="ghost" size="sm" aria-label="Close dialog" className="size-8 p-0">
                  <X />
                </Button>
              }
            />
          </div>
          {children}
          <div className="flex items-center justify-end gap-2 pt-1">
            <BaseDialog.Close
              render={
                <Button variant="outline" size="sm" disabled={busy}>
                  Cancel
                </Button>
              }
            />
            <Button variant={confirmTone} size="sm" disabled={busy} onClick={onConfirm}>
              {busy ? "Working..." : confirmLabel}
            </Button>
          </div>
        </BaseDialog.Popup>
      </BaseDialog.Portal>
    </BaseDialog.Root>
  );
}
