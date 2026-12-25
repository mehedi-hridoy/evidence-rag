/** Google Identity Services, for the optional "Continue with Google" of the demo (ADR-0069). */
// hl: else the button is in the language of the visitor's country, not that of the page.
export const GOOGLE_SCRIPT = "https://accounts.google.com/gsi/client?hl=en";

export interface GoogleId {
  initialize(options: {
    client_id: string;
    callback: (response: { credential: string }) => void;
    nonce: string;
    ux_mode: "popup";
  }): void;
  renderButton(parent: HTMLElement, options: Record<string, string | number>): void;
}

declare global {
  interface Window {
    google?: { accounts?: { id?: GoogleId } };
  }
}

let loading: Promise<GoogleId> | null = null;

/** Adds Google's script once; rejects when it is blocked, so the next page can try again. */
export function loadGoogle(): Promise<GoogleId> {
  const ready = window.google?.accounts?.id;
  if (ready) return Promise.resolve(ready);
  loading ??= new Promise<GoogleId>((resolve, reject) => {
    const script = document.createElement("script");
    const fail = () => {
      script.remove();
      loading = null;
      reject(new Error("Google sign-in did not load"));
    };
    script.src = GOOGLE_SCRIPT;
    script.async = true;
    script.onload = () => {
      const id = window.google?.accounts?.id;
      if (id) resolve(id);
      else fail();
    };
    script.onerror = fail;
    document.head.appendChild(script);
  });
  return loading;
}

/** Ties Google's token to this browser: the SHA-256 of the secret's 32 bytes, in hex. */
export async function googleNonce(secret: string): Promise<string> {
  const bytes = new Uint8Array(32);
  bytes.forEach((_, i) => (bytes[i] = parseInt(secret.slice(2 * i, 2 * i + 2), 16)));
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("");
}
