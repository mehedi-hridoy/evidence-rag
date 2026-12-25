import type { QueryClient } from "@tanstack/react-query";
import { COLLECTION_KEY, writeStored } from "./use-stored";
import { clearVisitor } from "./visitor";

/** Drop everything this browser holds about the visitor: secret, last collection, loaded data. */
export function forgetVisitor(qc: QueryClient): void {
  clearVisitor();
  writeStored(COLLECTION_KEY, "");
  qc.clear();
}
