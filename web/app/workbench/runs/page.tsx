import { redirect } from "next/navigation";
import { RESULTS_PATH } from "@/lib/routes";

export default function RunsPage() {
  redirect(RESULTS_PATH);
}
