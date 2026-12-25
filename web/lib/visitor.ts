/**
 * The visitor secret of the public demo (ADR-0069): 32 random bytes, kept in this browser and sent
 * only in the X-Visitor header. Never put it in a URL or a log.
 */
const STORAGE_KEY = "evidencerag.visitor";
const SECRET = /^[0-9a-f]{64}$/;

let demo = false;
/** Used when storage is blocked: the secret then lasts for this page load only. */
let memory: string | null = null;
/** Made for the welcome page's sign-in, and kept only once the visitor goes in. */
let pending: string | null = null;

/** Set from GET /health. While off, no header is sent. */
export function setDemoMode(on: boolean): void {
  demo = on;
}

export function isDemo(): boolean {
  return demo;
}

/** Forget the secret: the next one opens a new, empty space. */
export function clearVisitor(): void {
  memory = null;
  pending = null;
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* storage blocked */
  }
}

export function getVisitor(): string | null {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored && SECRET.test(stored)) return stored;
  } catch {
    /* storage blocked */
  }
  return memory;
}

function newSecret(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** The secret a sign-in is tied to before the visitor is in. It is not stored. */
export function pendingVisitor(): string {
  return getVisitor() ?? (pending ??= newSecret());
}

/** The existing secret, else a new one. */
export function createVisitor(): string {
  const existing = getVisitor();
  if (existing) return existing;
  const secret = pending ?? newSecret();
  pending = null;
  try {
    window.localStorage.setItem(STORAGE_KEY, secret);
  } catch {
    memory = secret; // storage blocked
  }
  return secret;
}

export function visitorHeaders(): Record<string, string> {
  const secret = demo ? getVisitor() : null;
  return secret ? { "X-Visitor": secret } : {};
}
