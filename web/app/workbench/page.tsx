import type { Metadata } from "next";
import { SystemDiagram } from "@/components/system-diagram";

export const metadata: Metadata = { title: "How it works" };

export default function WorkbenchPage() {
  return <SystemDiagram />;
}
