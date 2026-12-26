import { HomeLink } from "@/components/home-link";
import { m } from "@/lib/paraglide/messages";

// Shown at an address that no route of the application has (C01).
export function NotFoundPage() {
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.not_found_title()}</h1>
      <p className="mt-4">{m.not_found_text()}</p>
      <HomeLink />
    </main>
  );
}
