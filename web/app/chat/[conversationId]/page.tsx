import { Suspense } from "react";
import { ChatRoute } from "@/components/chat-route";

export default function Page() {
  return (
    <Suspense fallback={null}>
      <ChatRoute />
    </Suspense>
  );
}
