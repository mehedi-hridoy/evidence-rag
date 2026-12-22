import type { AnswerReport } from "@/lib/workbench-api";
import { TABLE, TD, TH, fmtMetric } from "./common";

const LABELS = ["supported", "misattributed", "unsupported", "uncited"] as const;

const rate = (mean: number | null | undefined, n: number) => fmtMetric({ mean: mean ?? null, n });

function Table({ caption, head, rows }: { caption: string; head: string[]; rows: Array<Array<string | number>> }) {
  return (
    <div data-testid={`answer-${caption}`} className="overflow-x-auto">
      <table className={TABLE}>
        <caption className="mb-1 text-left text-sm text-neutral-500">{caption}</caption>
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h} scope="col" className={TH}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, ...values]) => (
            <tr key={name}>
              <th scope="row" className={`${TD} font-normal`}>
                {name}
              </th>
              {values.map((v, i) => (
                <td key={head[i + 1]} className={TD}>
                  {v}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Whole-run answer metrics (#201); nothing for retrieval runs. Server numbers only. */
export function AnswerBlockView({ answer }: { answer: AnswerReport | null | undefined }) {
  if (!answer) return null;
  const { abstention: a, verdicts: v, verify_parse_error: parse, citations } = answer;
  return (
    <section className="space-y-4" aria-labelledby="answer-block-heading">
      <h2 id="answer-block-heading" className="font-medium">Answer metrics</h2>
      <p className="text-sm">Done questions: {answer.n_items}</p>
      <Table
        caption="Abstention"
        head={["Metric", "Value"]}
        rows={[
          ["Precision", rate(a.precision, a.n_abstained)],
          ["Recall", rate(a.recall, a.n_unanswerable)],
          ["True positives", a.tp],
          ["False positives", a.fp],
          ["False negatives", a.fn],
        ]}
      />
      <Table
        caption="Claim verdicts"
        head={["Verdict", "Claims", "Micro share"]}
        rows={LABELS.map((l) => [l, v[l], rate(v.micro[l], v.claims_total)])}
      />
      <Table
        caption="Other"
        head={["Metric", "Value"]}
        rows={[
          ["Claims total", v.claims_total],
          ["Questions with verdicts", v.n_questions],
          ["Supported share (macro)", rate(v.macro_supported_share.mean, v.macro_supported_share.n)],
          ["Verifier parse errors", rate(parse.rate, parse.n)],
          ["Cut off at length limit", answer.length_count],
          ["Citations", citations.total],
          ["Unresolved citations", citations.unresolved],
        ]}
      />
    </section>
  );
}
