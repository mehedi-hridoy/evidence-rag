export const GROUP_LABELS = ["Today", "Yesterday", "Previous 7 days", "Older"] as const;
export type GroupLabel = (typeof GROUP_LABELS)[number];

/** Local calendar day, `daysAgo` days before `now` (Date handles month ends and DST). */
function startOfDay(now: Date, daysAgo: number): number {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysAgo).getTime();
}

/** Bucket conversations by the local day of their last activity; empty groups are omitted. */
export function groupByDate<T extends { last_activity_at: string }>(
  items: T[],
  now: Date = new Date(),
): { label: GroupLabel; items: T[] }[] {
  const starts = [startOfDay(now, 0), startOfDay(now, 1), startOfDay(now, 7)];
  const groups = GROUP_LABELS.map((label) => ({ label, items: [] as T[] }));
  for (const item of items) {
    const at = Date.parse(item.last_activity_at);
    const i = starts.findIndex((s) => at >= s);
    groups[i === -1 ? groups.length - 1 : i].items.push(item);
  }
  return groups.filter((g) => g.items.length > 0);
}
