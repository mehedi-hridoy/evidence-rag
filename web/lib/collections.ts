import type { Collection } from "./api";

/** Without the documents of the test sets, which only the test results use (ADR-0058). */
export const ownCollections = (items: Collection[]) => items.filter((c) => !c.test_data);
