import { expect } from "vitest";
import {
  call,
  type ProviderProcess,
  proofFor,
  providerAddress,
  providerProcess,
} from "./instances.js";

// The browser's part of a trip through the mock provider of `infra/oidc/`, played by hand: it
// answers without a login page (ADR-0017).
export const BINDING = "__Host-oidc";

export type Started = { base: string; authorizationUrl: URL; binding: string };

export function origin(base: string): string {
  return new URL(base).origin;
}

// The provider has no health check: wait for the discovery document of the issuer, as a person's
// browser would be refused before it.
async function providerIsUp(provider: ProviderProcess): Promise<void> {
  const deadline = Date.now() + 15_000;
  const address = `${providerAddress()}/${provider}/.well-known/openid-configuration`;
  while (Date.now() < deadline) {
    if ((await fetch(address).catch(() => undefined))?.ok) return;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`no discovery document at ${address}`);
}

export async function start(provider: ProviderProcess = "main"): Promise<Started> {
  const base = providerProcess(provider);
  await providerIsUp(provider);
  const response = await call(base, "/api/auth/oidc/sign-in", {
    method: "POST",
    headers: proofFor(base),
  });
  expect(response.status).toBe(200);
  const cookie = response.headers
    .getSetCookie()
    .find((line) => line.startsWith(`${BINDING}=`) && !/Max-Age=0/i.test(line));
  expect(cookie, "the binding cookie").toBeDefined();
  const body = (await response.json()) as { authorization_url: string };
  return {
    base,
    authorizationUrl: new URL(body.authorization_url),
    binding: (cookie as string).slice(0, (cookie as string).indexOf(";")),
  };
}

/** The browser goes to the provider, which sends it back: the query of the return. */
export async function atProvider(started: Started): Promise<string> {
  const response = await fetch(started.authorizationUrl, { redirect: "manual" });
  expect(response.status).toBe(302);
  const returned = new URL(response.headers.get("location") as string);
  expect(returned.origin + returned.pathname).toBe(
    `${origin(started.base)}/api/auth/oidc/callback`,
  );
  return returned.search;
}

export function giveBack(base: string, query: string, cookie?: string): Promise<Response> {
  return call(base, `/api/auth/oidc/callback${query}`, {
    headers: cookie === undefined ? {} : { Cookie: cookie },
  });
}
