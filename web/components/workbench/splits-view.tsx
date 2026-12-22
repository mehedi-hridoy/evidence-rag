import type { AnswerSplits, RunSplits, SplitCell } from "@/lib/workbench-api";
import { detectLang } from "@/lib/lang";
import { COLS, TABLE, TD, TH, fmtMetric } from "./common";

const LANG_NAMES: Record<string, string> = { en: "English", bn: "বাংলা", other: "other" };

/** Language code with its native name; Bangla text carries lang="bn" so it gets the right font. */
export function LangLabel({ code }: { code: string }) {
  const name = LANG_NAMES[code] ?? code;
  if (name === code) return <>{code}</>;
  return (
    <>
      <span lang={detectLang(name)}>{name}</span> ({code})
    </>
  );
}

const cellText = (cell: SplitCell, name: string) =>
  cell.n_questions === 0 ? "-" : fmtMetric(cell.metrics.find((x) => x.name === name));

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
      <table className={TABLE}>
        <caption className="mb-1 text-left text-sm text-neutral-500">{title}</caption>
        <thead>
          <tr>
            {[head, "Questions", ...COLS].map((h) => (
              <th key={h} scope="col" className={TH}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)}>
              <th scope="row" className={`${TD} font-normal`}>
                {label(r)}
              </th>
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
    <section className="space-y-4" aria-labelledby="splits-heading">
      <h2 id="splits-heading" className="font-medium">Language and register splits</h2>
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

type AnswerCell = Omit<AnswerSplits["by_register"][number], "register">;

const rate = (mean: number | null | undefined, n: number) => fmtMetric({ mean: mean ?? null, n });

/** Column header and server value with its own denominator. */
const ANSWER_COLS: Array<[string, (c: AnswerCell) => string]> = [
  ["Abstention precision", (c) => rate(c.abstention.precision, c.abstention.tp + c.abstention.fp)],
  ["Abstention recall", (c) => rate(c.abstention.recall, c.abstention.n_unanswerable)],
  ...["supported", "misattributed", "unsupported", "uncited"].map(
    (label): [string, (c: AnswerCell) => string] => [
      `Claims ${label}`,
      (c) => rate(c.verdicts.micro[label], c.verdicts.claims_total),
    ],
  ),
  ["Supported share (macro)", (c) => rate(c.verdicts.macro_supported_share.mean, c.verdicts.macro_supported_share.n)],
  ["Verifier parse errors", (c) => rate(c.verify_parse_error.rate, c.verify_parse_error.n)],
];

function AnswerTable<T extends AnswerCell>({
  title,
  head,
  rows,
  label,
  rowKey,
  unlabelled,
}: {
  title: string;
  head: string;
  rows: T[];
  label: (row: T) => React.ReactNode;
  rowKey: (row: T) => string;
  unlabelled: number;
}) {
  return (
    <div data-testid={`answer-split-${title}`} className="overflow-x-auto">
      <table className={TABLE}>
        <caption className="mb-1 text-left text-sm text-neutral-500">{title}</caption>
        <thead>
          <tr>
            {[head, "Questions", "Scored", ...ANSWER_COLS.map(([h]) => h)].map((h) => (
              <th key={h} scope="col" className={TH}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)}>
              <th scope="row" className={`${TD} font-normal`}>
                {label(r)}
              </th>
              <td className={TD}>{r.n_questions}</td>
              <td className={TD}>{r.n_items}</td>
              {ANSWER_COLS.map(([h, value]) => (
                <td key={h} className={TD}>
                  {r.n_items === 0 ? "-" : value(r)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {unlabelled > 0 && (
        <p role="note" className="mt-1 text-xs text-amber-700 dark:text-amber-300">
          {unlabelled} question(s) have no label and are not in this table.
        </p>
      )}
    </div>
  );
}

/** Answer metrics per question language and register (#188); nothing for retrieval runs. */
export function AnswerSplitsView({ splits }: { splits: AnswerSplits | null | undefined }) {
  if (!splits) return null;
  return (
    <section className="space-y-4" aria-labelledby="answer-splits-heading">
      <h2 id="answer-splits-heading" className="font-medium">Answer metrics by language and register</h2>
      <AnswerTable
        title="By question language"
        head="Language"
        rows={splits.by_query_language}
        rowKey={(r) => r.language}
        label={(r) => <LangLabel code={r.language} />}
        unlabelled={splits.unlabelled_query_language}
      />
      <AnswerTable
        title="By register"
        head="Register"
        rows={splits.by_register}
        rowKey={(r) => r.register}
        label={(r) => r.register}
        unlabelled={splits.unlabelled_register}
      />
    </section>
  );
}
