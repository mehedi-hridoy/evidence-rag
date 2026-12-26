import Link from "next/link";
import type { ReactNode } from "react";
import { PRIVACY_PATH } from "@/lib/routes";

export const REPO = "https://github.com/mehedi-hridoy/evidence-rag";
const link = "underline underline-offset-4 hover:text-foreground focus-visible:outline-2 focus-visible:outline-neutral-500";

/** One question from samples/documents/rental-agreement.md, as the app answers it. */
function Example() {
  return (
    <figure className="w-full max-w-md text-left">
      <div className="rounded-3xl border border-line p-5">
        <p className="ml-auto w-fit max-w-[85%] rounded-3xl bg-bubble px-4 py-2">What if I pay the rent late?</p>
        <p className="mt-4 leading-7">
          A late fee of 500 taka applies after the 10th day{" "}
          <span className="rounded-full bg-evidence px-1.5 py-0.5 text-xs font-medium text-evidence-ink">c1</span>
        </p>
        <blockquote className="mt-4 border-t border-line pt-4 text-sm leading-6 text-muted">
          <p className="mb-1 font-medium text-foreground">rental-agreement.md</p>
          The tenant shall pay a monthly rent of 18,500 taka by the 7th day of each month, by bank transfer.{" "}
          <mark className="bg-evidence text-evidence-ink">A late fee of 500 taka applies after the 10th day.</mark>
        </blockquote>
      </div>
      <figcaption className="mt-2 px-5 text-xs text-muted">Click a mark like c1 and the passage opens.</figcaption>
    </figure>
  );
}

/** The first screen of the public demo: what it does, shown once, and the way in. */
export function Welcome({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-5xl flex-col px-6 py-6">
      <p className="text-sm font-semibold">EvidenceRAG</p>
      <div className="flex flex-1 flex-col items-center justify-center gap-10 py-10 lg:flex-row lg:justify-between">
        <div className="flex max-w-md flex-col items-start gap-5">
          <h1 className="text-3xl leading-tight font-medium sm:text-4xl">Ask your documents. Check every answer.</h1>
          <p className="text-pretty text-muted">
            Each answer shows the passage it came from. If the documents don&apos;t say, it tells you so. Works in
            English and <span lang="bn">বাংলা</span>.
          </p>
          {children}
        </div>
        <Example />
      </div>
      <nav aria-label="About the project" className="flex flex-wrap gap-x-6 gap-y-2 text-sm text-muted">
        <a className={link} href={REPO}>
          Source code
        </a>
        <a className={link} href={`${REPO}#how-it-works`}>
          How it works
        </a>
        <a className={link} href={`${REPO}#the-problem-it-works-on`}>
          Test results
        </a>
        <Link className={link} href={PRIVACY_PATH}>
          Privacy
        </Link>
      </nav>
    </main>
  );
}
