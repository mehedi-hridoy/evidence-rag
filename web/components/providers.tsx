"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { AccessKeyPrompt } from "@/components/access-key-prompt";
import { DemoGate } from "@/components/demo-gate";

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }));
  return (
    <QueryClientProvider client={client}>
      <DemoGate>{children}</DemoGate>
      <AccessKeyPrompt />
    </QueryClientProvider>
  );
}
