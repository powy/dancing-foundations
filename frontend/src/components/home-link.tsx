import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { Link } from "@tanstack/react-router";
import { m } from "@/lib/paraglide/messages";

export function HomeLink() {
  return (
    <p className="mt-4">
      <ParaglideMessage
        message={m.accounts_home}
        markup={{ link: ({ children }) => <Link to="/">{children}</Link> }}
      />
    </p>
  );
}
