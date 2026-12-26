// The other processes of the stack (CTR-R28): a second process of the application on the same
// database, and the processes that sign in through the mock identity provider. The suite is told
// their addresses, as it is told the application's, and calls them with plain `fetch`: what it
// sends is what a browser would, by hand (Node's `fetch` has no cookie jar), and the answers are
// still checked against the document.
import { validatingFetch } from "./wrapper.js";

function addressOf(name: string): string {
  const address = process.env[name];
  if (address === undefined || address === "") {
    throw new Error(`${name} is not set: run the suite with \`mise run conformance\``);
  }
  return address;
}

/** The second process of the application: it shares the database, and so the rate-limit counters. */
export const secondProcess = (): string => addressOf("CONFORMANCE_SECOND_URL");

/** The identity provider's processes, one per issuer of `infra/oidc/config.json`. */
export type ProviderProcess = "main" | "wrong-audience" | "wrong-issuer" | "expired" | "new-person";

export function providerProcess(name: ProviderProcess): string {
  switch (name) {
    case "main":
      return addressOf("CONFORMANCE_OIDC_URL");
    case "wrong-audience":
      return addressOf("CONFORMANCE_OIDC_WRONG_AUDIENCE_URL");
    case "wrong-issuer":
      return addressOf("CONFORMANCE_OIDC_WRONG_ISSUER_URL");
    case "expired":
      return addressOf("CONFORMANCE_OIDC_EXPIRED_URL");
    case "new-person":
      return addressOf("CONFORMANCE_OIDC_NEW_PERSON_URL");
  }
}

/** The backoffice's process, which alone serves the operators' API (ADR-0114). */
export const operatorProcess = (): string => addressOf("CONFORMANCE_OPERATOR_URL");

/** The identity provider itself, whose issuers are `<address>/<issuer>`. */
export const providerAddress = (): string => addressOf("CONFORMANCE_OIDC_PROVIDER_URL");

/** The proof of a process's own origin that every request that changes state carries. */
export function proofFor(base: string): { Origin: string; "X-CSRF-Protection": string } {
  return { Origin: new URL(base).origin, "X-CSRF-Protection": "1" };
}

/** A request to a process by its address, checked against the document, redirects not followed. */
export async function call(base: string, path: string, init: RequestInit = {}): Promise<Response> {
  return validatingFetch(new URL(path, base), { redirect: "manual", ...init });
}

/**
 * The process the shutdown cases stop (`conformance/process/`): it is not behind the proxy, so its
 * own address is the one that refuses connections once it stops.
 */
export const stoppedProcess = (): string => addressOf("CONFORMANCE_STOP_URL");
