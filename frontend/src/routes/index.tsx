import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { createFileRoute, Link } from "@tanstack/react-router";
import { m } from "@/lib/paraglide/messages";

export const Route = createFileRoute("/")({
  component: HomePage,
});

function HomePage() {
  return (
    <main className="mx-auto max-w-md p-6">
      <p>
        <ParaglideMessage
          message={m.home_welcome}
          markup={{
            signup: ({ children }) => <Link to="/signup">{children}</Link>,
            signin: ({ children }) => <Link to="/sign-in">{children}</Link>,
          }}
        />
      </p>
    </main>
  );
}
