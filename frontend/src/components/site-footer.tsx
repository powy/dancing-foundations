import { Link } from "@tanstack/react-router";
import { m } from "@/lib/paraglide/messages";

// On every page, signed in or not (C01): the links to the legal pages.
export function SiteFooter() {
  return (
    <footer className="mx-auto max-w-2xl p-6 text-sm">
      <nav aria-label={m.legal_footer_label()}>
        <ul className="flex flex-wrap gap-4">
          <li>
            <Link to="/legal/notice">{m.legal_link_notice()}</Link>
          </li>
          <li>
            <Link to="/legal/privacy">{m.legal_link_privacy()}</Link>
          </li>
          <li>
            <Link to="/legal/cookies">{m.legal_link_cookies()}</Link>
          </li>
          <li>
            <Link to="/legal/terms">{m.legal_link_terms()}</Link>
          </li>
        </ul>
      </nav>
    </footer>
  );
}
