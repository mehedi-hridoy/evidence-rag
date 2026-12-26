import type { Metadata } from "next";
import { ResultsPage } from "@/components/results/results-page";

export const metadata: Metadata = { title: "Test results" };

export default function Results() {
  return <ResultsPage />;
}
