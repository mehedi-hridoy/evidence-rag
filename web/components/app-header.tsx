import Link from "next/link";

export function AppHeader() {
  return (
    <header className="flex items-center justify-between border-b border-neutral-200 px-4 py-2 dark:border-neutral-800">
      <h1 className="text-sm font-semibold">EvidenceRAG</h1>
      <nav aria-label="Main" className="flex gap-4 text-sm">
        <Link href="/collections" className="underline">
          Collections
        </Link>
        <Link href="/" className="underline">
          Chat
        </Link>
        <Link href="/workbench" className="underline">
          Workbench
        </Link>
      </nav>
    </header>
  );
}
