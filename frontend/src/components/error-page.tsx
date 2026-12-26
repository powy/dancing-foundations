import { HomeLink } from "@/components/home-link";
import { m } from "@/lib/paraglide/messages";

// Takes the place of a page that failed (C01). The router gives it the failure, which is not
// shown: its message is written for a developer, who finds it in the browser's console.
export function ErrorPage() {
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.error_title()}</h1>
      <p role="alert" className="mt-4">
        {m.error_text()}
      </p>
      <HomeLink />
    </main>
  );
}
