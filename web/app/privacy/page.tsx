import type { Metadata } from "next";
import Link from "next/link";
import { REPO } from "@/components/welcome";

export const metadata: Metadata = {
  title: "Privacy - EvidenceRAG",
  description: "What the EvidenceRAG demo stores, where it goes and when it is deleted.",
};

const link = "underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-neutral-500";

function Part({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="mb-2 text-lg font-medium">{title}</h2>
      <div className="space-y-3 leading-7">{children}</div>
    </section>
  );
}

/** The numbers here are those of services/sweep.py, storage/purge.py and storage/logins.py. */
export default function PrivacyPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-8 px-6 py-6">
      <p className="text-sm font-semibold">
        <Link href="/">EvidenceRAG</Link>
      </p>
      <header>
        <h1 className="mt-6 text-3xl font-medium">Privacy</h1>
        <p className="mt-3 text-muted">
          EvidenceRAG is a free demo of a personal, open-source project. It has no ads, and we do no tracking.
          Please do not upload anything private. Last changed on 26 December 2026.
        </p>
      </header>
      <Part title="What is stored">
        <ul className="list-disc space-y-2 pl-5">
          <li>The files you upload, your questions and the answers.</li>
          <li>
            A random code in your browser that opens your space. The server keeps only a one-way hash of it, so
            other visitors cannot see your files and chats.
          </li>
          <li>Your network address, only to apply the usage limits.</li>
          <li>
            A log of requests: the time, the page address and the result. No questions and no text from files.
          </li>
        </ul>
      </Part>
      <Part title="If you sign in with Google">
        <p>
          The first page loads the sign-in button from Google. So Google sees your network address and browser
          even if you do not sign in, and may use its own cookies.
        </p>
        <p>
          Signing in is optional. Google sends us your basic profile: an account number, and your name, email
          address and picture. We use only the account number, and store it as a one-way hash, to find your files
          and chats again. We do not store your name, email address or picture. We get no access to anything else
          in your Google account.
        </p>
      </Part>
      <Part title="Where it goes">
        <p>
          The names and text of your files, your questions and earlier messages in the chat are sent to
          Google&apos;s Gemini, which writes the answers. On the free plan used here, Google may use that text to improve its products, which includes training its
          AI, and people at Google may read it.
        </p>
        <p>
          The site runs on Vercel, Render and Neon. They handle the data to run the site, and may keep technical
          logs of their own. We do not sell your data or give it to anyone else.
        </p>
      </Part>
      <Part title="When it is deleted">
        <ul className="list-disc space-y-2 pl-5">
          <li>
            Without signing in: a chat about 7 days after its last message, and files about 7 days after the last
            upload, once no chat uses them.
          </li>
          <li>Signed in with Google: the same, after about 30 days.</li>
          <li>The hash of your Google account number: about 60 days after you last signed in.</li>
          <li>The network address: after about two days.</li>
          <li>
            At any time: press &quot;Delete my data&quot; in the sidebar. Your files and chats disappear at once and
            are erased from our database soon after. The
            database provider can keep its own history a little longer. This does not reach text that Google already received.
          </li>
        </ul>
      </Part>
      <Part title="Questions">
        <p>
          Open an issue on{" "}
          <a className={link} href={`${REPO}/issues`}>
            GitHub
          </a>
          . Issues are public, so leave out anything private. The{" "}
          <a className={link} href={REPO}>
            source code
          </a>{" "}
          shows exactly what is stored.
        </p>
      </Part>
    </main>
  );
}
