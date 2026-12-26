// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createHash } from "node:crypto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const nav = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/chat/new",
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
}));

import { listCollections } from "@/lib/api";
import { UNAUTHORIZED_EVENT } from "@/lib/access-key";
import { GOOGLE_SCRIPT, type GoogleId } from "@/lib/google";
import { COLLECTION_KEY } from "@/lib/use-stored";
import { getVisitor, setDemoMode } from "@/lib/visitor";
import { AppSidebar } from "./app-sidebar";
import { DemoGate } from "./demo-gate";
import { DemoUploadNote } from "./demo-upload-note";

const KEY = "evidencerag.visitor";
let health: Record<string, unknown>;
let routes: Record<string, () => Response>;
let calls: Array<{ key: string; init?: RequestInit }>;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const refuse = (status: number, code: string, message: string) => () =>
  json({ error: { code, message, retryable: false } }, status);
const sent = (key: string) => calls.filter((c) => c.key === key);

const google = {
  initialize: vi.fn<GoogleId["initialize"]>(),
  renderButton: vi.fn<GoogleId["renderButton"]>((parent) => {
    parent.appendChild(Object.assign(document.createElement("button"), { textContent: "G" }));
  }),
};
const signIn = () => act(async () => google.initialize.mock.lastCall![0].callback({ credential: "tok" }));
const script = () => document.querySelector<HTMLScriptElement>(`script[src="${GOOGLE_SCRIPT}"]`);

beforeEach(() => {
  calls = [];
  health = { status: "ok", demo: true, google_client_id: "client-1" };
  routes = {
    "GET /health": () => json(health),
    "GET /login": () => json({ account: false }),
    "POST /login": () => {
      routes["GET /login"] = () => json({ account: true });
      return json({ account: true });
    },
    "DELETE /login": () => new Response(null, { status: 204 }),
  };
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${new URL(url).pathname.replace("/api/v1", "")}`;
    calls.push({ key, init });
    return routes[key]?.() ?? json({ items: [], next_cursor: null });
  });
  window.google = { accounts: { id: google } };
  google.initialize.mockClear();
  google.renderButton.mockClear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  delete window.google;
  script()?.remove();
  setDemoMode(false);
});

const start = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DemoGate>
        <AppSidebar selectedId={null} onNavigate={() => {}} onSearch={() => {}} onCollapse={() => {}} />
        <DemoUploadNote />
      </DemoGate>
    </QueryClientProvider>,
  );
const tryButton = () => screen.findByRole("button", { name: "Try the demo" });
const drawn = () => screen.findByRole("button", { name: "G" });
const returning = () => window.localStorage.setItem(KEY, "ab".repeat(32));
const noLogin = () => {
  expect(screen.queryByRole("button", { name: /Sign (in|out)/ })).toBeNull();
  expect(screen.queryByText(/30 days/)).toBeNull();
  expect(script()).toBeNull();
  expect(google.initialize).not.toHaveBeenCalled();
  expect(sent("GET /login")).toHaveLength(0);
};

describe("no sign-in", () => {
  it.each([
    ["no client id", { demo: true, google_client_id: null }],
    ["an older server", { demo: true }],
  ])("leaves no trace with %s", async (_name, body) => {
    health = body;
    start();
    fireEvent.click(await tryButton());
    await screen.findByRole("button", { name: "Delete my data" });
    noLogin();
  });

  it("leaves no trace with the demo off, client id or not", async () => {
    health = { demo: false, google_client_id: "client-1" };
    start();
    await screen.findByRole("link", { name: "Test results" });
    noLogin();
  });

  it("keeps Try the demo when Google's script is blocked", async () => {
    delete window.google;
    start();
    await waitFor(() => expect(script()).toBeTruthy());
    await act(async () => void script()!.onerror!(new Event("error")));
    expect(screen.queryByText(/30 days/)).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(await tryButton());
    expect(await screen.findByRole("button", { name: "Delete my data" })).toBeTruthy();
  });
});

describe("sign-in on the first page", () => {
  it("ties the token to a secret that is stored only once signed in", async () => {
    start();
    await drawn();
    expect(await tryButton()).toBeTruthy();
    expect(screen.getByText(/We don't store your name or email/)).toBeTruthy();
    expect(getVisitor()).toBeNull();
    const options = google.initialize.mock.lastCall![0];
    expect(options).toMatchObject({ client_id: "client-1", ux_mode: "popup" });

    await signIn();
    const secret = getVisitor()!;
    expect(options.nonce).toBe(createHash("sha256").update(Buffer.from(secret, "hex")).digest("hex"));
    const post = sent("POST /login")[0].init!;
    expect((post.headers as Record<string, string>)["X-Visitor"]).toBe(secret);
    expect(JSON.parse(post.body as string)).toEqual({ credential: "tok" });
    expect(await screen.findByRole("button", { name: "Sign out" })).toBeTruthy();
    expect(screen.getByText(/deleted after 30 days/)).toBeTruthy();
  });

  it.each([
    [401, "login_failed"],
    [503, "unavailable"],
  ])("shows the server's message when sign-in fails (%s)", async (status, code) => {
    routes["POST /login"] = refuse(status, code, "Google sign-in did not work. Try again.");
    const asked = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, asked);
    start();
    await drawn();
    await signIn();
    expect((await screen.findByRole("alert")).textContent).toBe("Google sign-in did not work. Try again.");
    expect(await tryButton()).toBeTruthy();
    expect(getVisitor()).toBeNull();
    expect(asked).not.toHaveBeenCalled();
    window.removeEventListener(UNAUTHORIZED_EVENT, asked);
  });
});

describe("in the demo", () => {
  it("signs in from the sidebar with the same secret", async () => {
    returning();
    start();
    fireEvent.click(await screen.findByRole("button", { name: "Sign in with Google" }));
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    await drawn();
    await signIn();
    expect(await screen.findByRole("button", { name: "Sign out" })).toBeTruthy();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(getVisitor()).toBe("ab".repeat(32));
  });

  it("closes the sign-in dialog with Escape", async () => {
    returning();
    start();
    fireEvent.click(await screen.findByRole("button", { name: "Sign in with Google" }));
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("signs out, forgets everything and returns to the first page", async () => {
    returning();
    window.localStorage.setItem(COLLECTION_KEY, "c1");
    routes["GET /login"] = () => json({ account: true });
    start();
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await tryButton()).toBeTruthy();
    expect(sent("DELETE /login")).toHaveLength(1);
    expect(getVisitor()).toBeNull();
    expect(window.localStorage.getItem(COLLECTION_KEY)).toBe("");
  });

  it("goes back to the first page with the message when the sign-in expired", async () => {
    returning();
    start();
    await screen.findByRole("button", { name: "Delete my data" });
    routes["GET /collections"] = refuse(401, "login_expired", "Your sign-in ended. Sign in again.");
    await act(async () => void (await listCollections().catch(() => {})));
    expect((await screen.findByRole("alert")).textContent).toBe("Your sign-in ended. Sign in again.");
    expect(await tryButton()).toBeTruthy();
    expect(getVisitor()).toBeNull();
    expect(nav.replace).toHaveBeenCalledWith("/chat/new");
  });
});
