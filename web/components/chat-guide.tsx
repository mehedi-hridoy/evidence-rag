import { Check, Minus } from "lucide-react";

export const SUMMARISE = "Summarise this document";
export const STARTERS = [SUMMARISE, "What are the key points?"];
/** For the files in samples/, which every visitor of the public demo can ask about. */
export const SAMPLE_STARTERS = [
  "How much is the rent, and when is it due?",
  "What do Bengal tigers eat?",
  "জামদানি কী?",
];

const CAN = [
  "Find one fact in a long document and open the place it came from",
  "Summarise a report, a contract or one chapter of a book",
  "Ask in English or Bangla",
  "Ask general questions too (those answers have no source)",
];
const CANNOT = [
  "Read scanned pages, photos, Word or Excel files",
  "Look things up on the internet, like news or prices",
  "Count or add things up across a whole document",
];

/** What a person can and cannot do here, on the first screen. */
export function ChatGuide() {
  return (
    <div className="mx-auto grid w-full max-w-3xl gap-x-8 gap-y-5 px-7 pt-4 text-sm sm:grid-cols-2">
      {[
        { title: "What you can do", items: CAN, Icon: Check },
        { title: "What it cannot do", items: CANNOT, Icon: Minus },
      ].map(({ title, items, Icon }) => (
        <section key={title}>
          <h3 className="font-medium">{title}</h3>
          <ul className="mt-2 space-y-1.5 text-muted">
            {items.map((t) => (
              <li key={t} className="flex gap-2">
                <Icon aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" /> {t}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
