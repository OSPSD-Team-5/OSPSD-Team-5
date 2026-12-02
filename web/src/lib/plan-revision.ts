import type { DraftPlan } from "@/api/types";

/**
 * Computes a deterministic short revision tag for `plan` so any edit immediately invalidates an
 * earlier user approval.
 */
export function computePlanRevision(plan: DraftPlan): string {
  const canonical = JSON.stringify({
    assignmentTitle: plan.assignmentTitle.trim(),
    dropboxPath: plan.dropboxPath.trim(),
    trelloListId: plan.trelloListId?.trim() ?? null,
    tasks: plan.tasks.map((task) => ({
      id: task.id,
      title: task.title.trim(),
      owner: task.owner.trim(),
      dueDate: task.dueDate.trim(),
    })),
    events: plan.events.map((event) => ({
      id: event.id,
      title: event.title.trim(),
      start: event.start.trim(),
      end: event.end.trim(),
    })),
  });

  let hash = 0x811c9dc5;
  for (let i = 0; i < canonical.length; i += 1) {
    hash ^= canonical.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return `rev-${(hash >>> 0).toString(16).padStart(8, "0")}`;
}
