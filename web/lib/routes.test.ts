import { describe, expect, it } from "vitest";
import {
  chatHref,
  initialSession,
  landingPath,
  newChatHref,
  onCreated,
  onParamChange,
  traceHref,
} from "./routes";

describe("routes", () => {
  it("builds hrefs", () => {
    expect(chatHref("c1")).toBe("/chat/c1");
    expect(newChatHref("col 1")).toBe("/chat/new?collection=col%201");
    expect(traceHref("t1")).toBe("/workbench/traces/t1");
  });
  it("lands on the latest conversation or collections", () => {
    expect(landingPath({ id: "x" })).toBe("/chat/x");
    expect(landingPath(undefined)).toBe("/collections");
  });
  it("keeps the thread mounted when the URL catches up with a created conversation", () => {
    let s = initialSession("new");
    s = onCreated(s, "c9");
    s = onParamChange(s, "c9");
    expect(s.key).toBe("new");
    expect(s.param).toBe("c9");
    s = onParamChange(s, "c2");
    expect(s.key).toBe("c2");
  });
  it("is referentially stable for an unchanged param", () => {
    const s = initialSession("a");
    expect(onParamChange(s, "a")).toBe(s);
  });
});
