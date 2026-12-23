import { describe, expect, it } from "vitest";
import { groupByDate } from "./group-conversations";

// Local time throughout: "now" is 10 March 2026, 09:00.
const now = new Date(2026, 2, 10, 9, 0);
const at = (month: number, day: number, hour = 12) => ({
  id: `${month}-${day}-${hour}`,
  last_activity_at: new Date(2026, month, day, hour).toISOString(),
});
const ids = (items: ReturnType<typeof at>[]) =>
  Object.fromEntries(groupByDate(items, now).map((g) => [g.label, g.items.map((i) => i.id)]));

describe("groupByDate", () => {
  it("buckets by local calendar day, not by elapsed hours", () => {
    expect(
      ids([
        at(2, 10, 0), // today at midnight
        at(2, 9, 23), // ten hours ago, but yesterday
        at(2, 8), // two days ago
        at(2, 3, 0), // seven days ago: still "Previous 7 days"
        at(2, 2, 23), // eight days ago
      ]),
    ).toEqual({
      Today: ["2-10-0"],
      Yesterday: ["2-9-23"],
      "Previous 7 days": ["2-8-12", "2-3-0"],
      Older: ["2-2-23"],
    });
  });

  it("omits empty groups and keeps the server order inside a group", () => {
    expect(groupByDate([at(0, 1), at(0, 2)], now)).toEqual([
      { label: "Older", items: [at(0, 1), at(0, 2)] },
    ]);
    expect(groupByDate([], now)).toEqual([]);
  });
});
