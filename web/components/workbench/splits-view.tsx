import type { RunSplits, SplitCell } from "@/lib/workbench-api";
import { detectLang } from "@/lib/lang";
import { TABLE, TD, TH } from "./common";

const COLS = ["recall_at_budget", "hit_at_budget", "mrr_at_k", "budget_fill"];
const EMPTY = "–";

const LANG_NAMES: Record<string, string> = { en: "English", bn: "বাংলা", other: "other" };

/** Language code with its native name; Bangla text carries lang="bn" so it gets the right font. */
export function LangLabel({ code }: { code: string }) {
  const name = LANG_NAMES[code] ?? code;
  return (
    <>
      <span lang={detectLang(name)}>{name}</span> ({code})
    </>
  );
}

function cellText(cell: SplitCell, name: string): string {
  if (cell.n_questions === 0) return EMPTY;
  const m = cell.metrics.find((x) => x.name === name);
  if (!m) return EMPTY;
  return `${m.mean == null ? EMPTY : m.mean.toFixed(3)} (n=${m.n})`;
}

function SplitTable<T extends SplitCell>({
  title,
  head,
  rows,
  label,
  rowKey,
}: {
  title: string;
  head: string;
  rows: T[];
  label: (row: T) => React.ReactNode;
  rowKey: (row: T) => string;
}) {
  return (
    <div data-testid={`split-${title}`}>
      <h3 className="mb-1 text-sm text-neutral-500">{title}</h3>
      <table className={TABLE}>
        <thead>
          <tr>
            {[head, "Questions", ...COLS].map((h) => (
              <th key={h} className={TH}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)}>
              <td className={TD}>{label(r)}</td>
              <td className={TD}>{r.n_questions}</td>
              {COLS.map((c) => (
                <td key={c} className={TD}>
                  {cellText(r, c)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Language/register splits; renders nothing when the run has none (old run or API without #152). */
export function SplitsView({ splits }: { splits: RunSplits | null | undefined }) {
  if (!splits) return null;
  const pair = splits.by_language_pair ?? [];
  const reg = splits.by_register ?? [];
  const lang = splits.by_query_language ?? [];
  if (pair.length + reg.length + lang.length === 0) return null;
  return (
    <section className="space-y-4" aria-label="Language and register splits">
      <h2 className="font-medium">Language and register splits</h2>
      {pair.length > 0 && (
        <SplitTable
          title="By question and evidence language"
          head="Question / evidence"
          rows={pair}
          rowKey={(r) => `${r.query_language}-${r.document_language}`}
          label={(r) => (
            <>
              <LangLabel code={r.query_language} /> / <LangLabel code={r.document_language} />
            </>
          )}
        />
      )}
      {reg.length > 0 && (
        <SplitTable title="By register" head="Register" rows={reg} rowKey={(r) => r.register} label={(r) => r.register} />
      )}
      {lang.length > 0 && (
        <SplitTable
          title="By question language"
          head="Language"
          rows={lang}
          rowKey={(r) => r.language}
          label={(r) => <LangLabel code={r.language} />}
        />
      )}
    </section>
  );
}
