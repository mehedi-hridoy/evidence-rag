import { redirect } from "next/navigation";

export default function WorkbenchIndex() {
  redirect("/workbench/runs");
}
