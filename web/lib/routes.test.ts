import { describe, expect, it } from "vitest";
import {
  chatHref,
  initialSession,
  newChatHref,
  newChatPath,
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
  it("has a new-chat path with no collection, where / goes", () => {
    expect(newChatPath).toBe("/chat/new");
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
  it("starts a fresh thread for New chat after a chat was created", () => {
    const first = initialSession("new:");
    let s = onParamChange(onCreated(first, "c9"), "c9");
    expect(s.mount).toBe(first.mount);
    s = onParamChange(s, "new:");
    expect(s.created).toBeNull();
    expect(s.key).toBe("new:");
    expect(s.mount).not.toBe(first.mount);
  });
  it("is referentially stable for an unchanged param", () => {
    const s = initialSession("a");
    expect(onParamChange(s, "a")).toBe(s);
  });
});
