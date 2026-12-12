import { AppHeader } from "@/components/app-header";
import { LandingRedirect } from "@/components/landing-redirect";

export default function Home() {
  return (
    <div className="flex h-screen flex-col">
      <AppHeader />
      <LandingRedirect />
    </div>
  );
}
