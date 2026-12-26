import { expect, it } from "vitest";
import type { Collection } from "./api";
import { ownCollections } from "./collections";

it("leaves out the documents of the test sets", () => {
  const c = (id: string, test_data: boolean) => ({ id, test_data }) as Collection;
  expect(ownCollections([c("exp", true), c("mine", false)]).map((x) => x.id)).toEqual(["mine"]);
});
