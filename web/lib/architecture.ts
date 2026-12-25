/** The system as drawn on "How it works". Change it together with the pipeline (ADR-0058). */

export interface Part {
  title: string;
  detail: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

const col = (n: number) => 200 + n * 160;
const step = (n: number, y: number, title: string, detail: string): Part => ({ title, detail, x: col(n), y, w: 136, h: 64 });
const ASK = 48;
const SHARED = 214;
const ADD = 388;

export const PARTS = {
  browser: { title: "Your browser", detail: "Next.js app", x: 10, y: 48, w: 140, h: 404 },
  clear: step(0, ASK, "Clear question", "for follow-ups"),
  search: step(1, ASK, "Search", "by meaning"),
  pick: step(2, ASK, "Pick passages", "the best that fit"),
  write: step(3, ASK, "Write answer", "word by word"),
  check: step(4, ASK, "Check answer", "every sentence"),
  embedder: step(1, SHARED, "Embedding model", "text to numbers"),
  database: step(2, SHARED, "Database", "Postgres, pgvector"),
  llm: step(3, SHARED, "Language model", "writes the answer"),
  checker: step(4, SHARED, "Checking model", "compares two texts"),
  read: step(0, ADD, "Read the file", "PDF, Markdown, text"),
  cut: step(1, ADD, "Cut into passages", "about 256 tokens"),
} satisfies Record<string, Part>;
export type PartId = keyof typeof PARTS;

/** Lines between the parts, drawn in the direction the data moves. */
export const LINES = {
  browserRead: "M150 420H198",
  readCut: "M336 420H358",
  cutEmbedder: "M428 388V280",
  embedderDatabase: "M496 246H518",
  browserClear: "M150 80H198",
  clearLlm: "M268 112V148Q268 158 278 158H708Q718 158 718 168V212",
  clearSearch: "M336 80H358",
  searchEmbedder: "M428 112V212",
  databasePick: "M588 214V114",
  pickWrite: "M656 80H678",
  writeLlm: "M768 112V212",
  writeCheck: "M816 80H838",
  checkChecker: "M908 112V212",
  checkBrowser: "M908 48V16Q908 6 898 6H90Q80 6 80 16V46",
} as const;
export type LineId = keyof typeof LINES;

export interface Step {
  title: string;
  text: string;
  parts: PartId[];
  lines: LineId[];
}

export const PATHS: { title: string; steps: Step[] }[] = [
  {
    title: "When you add a document",
    steps: [
      {
        title: "Read the file",
        text: "The text is taken out of your PDF, Markdown or text file, with its pages and headings.",
        parts: ["browser", "read"],
        lines: ["browserRead"],
      },
      {
        title: "Cut it into passages",
        text: "Short pieces of about 256 tokens. Each one repeats the end of the one before it, so less is lost at the cuts.",
        parts: ["read", "cut"],
        lines: ["readCut"],
      },
      {
        title: "Turn passages into numbers",
        text: "A model gives texts with a similar meaning similar numbers, in English and Bangla.",
        parts: ["cut", "embedder"],
        lines: ["cutEmbedder"],
      },
      {
        title: "Store them",
        text: "PostgreSQL keeps the text and the numbers side by side. Now the document can be searched.",
        parts: ["embedder", "database"],
        lines: ["embedderDatabase"],
      },
    ],
  },
  {
    title: "When you ask a question",
    steps: [
      {
        title: "Make the question clear",
        text: "“How long is it?” becomes “How long is the Padma Bridge?”. A first question skips this.",
        parts: ["browser", "clear", "llm"],
        lines: ["browserClear", "clearLlm"],
      },
      {
        title: "Turn it into numbers",
        text: "The same model that read your documents now reads the question.",
        parts: ["clear", "search", "embedder"],
        lines: ["clearSearch", "searchEmbedder"],
      },
      {
        title: "Find the closest passages",
        text: "The database compares the question with every passage and returns the 20 closest in meaning.",
        parts: ["embedder", "database", "pick"],
        lines: ["embedderDatabase", "databasePick"],
      },
      {
        title: "Pick what the model may read",
        text: "The best passages are kept until the reading space is full. The rest are left out.",
        parts: ["pick", "write"],
        lines: ["pickWrite"],
      },
      {
        title: "Write the answer",
        text: "The language model is told to use only those passages, to cite them, and to say so when the answer is not there.",
        parts: ["write", "llm"],
        lines: ["writeLlm"],
      },
      {
        title: "Check every sentence",
        text: "As soon as the answer is written, another model compares each sentence with the passage it cites and marks the ones that do not match.",
        parts: ["write", "check", "checker"],
        lines: ["writeCheck", "checkChecker"],
      },
      {
        title: "Open the sources",
        text: "The answer appears while it is written. Click a citation to open the exact place in your document.",
        parts: ["check", "browser"],
        lines: ["checkBrowser"],
      },
    ],
  },
];

export const STEPS = PATHS.flatMap((p) => p.steps);
