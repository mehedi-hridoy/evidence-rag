import { redirect } from "next/navigation";
import { newChatPath } from "@/lib/routes";

export default function Home() {
  redirect(newChatPath);
}
