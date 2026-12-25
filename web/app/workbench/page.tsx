import type { Metadata } from "next";
import { LivePage } from "@/components/pipeline/live-page";

export const metadata: Metadata = { title: "How it works" };

export default function WorkbenchPage() {
  return <LivePage />;
}
