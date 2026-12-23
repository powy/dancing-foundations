import { m } from "@/lib/paraglide/messages";
import { LegalPage } from "./legal-page";

// The cookies the site sets, all strictly necessary. The session cookie is named for production
// (ADR-0018); development uses a plain name.
const SESSION_COOKIE = "__Host-session";
const LANGUAGE_COOKIE = "PARAGLIDE_LOCALE";
const SIGN_IN_BINDING_COOKIE = "__Host-oidc";

export function CookiesPage() {
  const rows = [
    [SESSION_COOKIE, m.legal_cookies_session_purpose(), m.legal_cookies_session_lifetime()],
    [SIGN_IN_BINDING_COOKIE, m.legal_cookies_binding_purpose(), m.legal_cookies_binding_lifetime()],
    [LANGUAGE_COOKIE, m.legal_cookies_locale_purpose(), m.legal_cookies_locale_lifetime()],
  ] as const;
  return (
    <LegalPage title={m.legal_cookies_title()}>
      <p className="mt-4">{m.legal_cookies_intro()}</p>
      <table className="mt-4 w-full text-left text-sm">
        <thead>
          <tr>
            <th scope="col">{m.legal_cookies_table_name()}</th>
            <th scope="col">{m.legal_cookies_table_purpose()}</th>
            <th scope="col">{m.legal_cookies_table_lifetime()}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, purpose, lifetime]) => (
            <tr key={name}>
              <td>
                <code>{name}</code>
              </td>
              <td>{purpose}</td>
              <td>{lifetime}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-4">{m.legal_cookies_future()}</p>
    </LegalPage>
  );
}
