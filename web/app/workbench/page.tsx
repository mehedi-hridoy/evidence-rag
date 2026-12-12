import Link from "next/link";

export default function WorkbenchPage() {
  return (
    <main className="mx-auto max-w-2xl p-8">
      <h1 className="text-xl font-semibold">Workbench</h1>
      <p className="mt-2 text-sm text-neutral-500">
        Runs, comparisons and the trace viewer will live here. Not built yet.
      </p>
      <Link href="/" className="mt-4 inline-block text-sm underline">
        Back to chat
      </Link>
    </main>
  );
}
