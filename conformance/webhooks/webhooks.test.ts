import { createHmac, randomUUID } from "node:crypto";
import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress, validatingFetch } from "../src/wrapper.js";

// The delivery events of the email provider (ADR-0066). The signing secret is the one of
// `contract/conformance.env`: a fixed value, since the suite signs what it sends. What a processed
// event changes is private to the backend (`CASE-HOOKS-004`).
const PATH = "/api/webhooks/resend";
const KEY = Buffer.from("Y29uZm9ybWFuY2Utc3VpdGUtd2ViaG9vay1rZXk=", "base64");
// An event of a type the application processes (a permanent bounce), for an address no account has.
const EVENT_BODY = JSON.stringify({
  type: "email.bounced",
  created_at: "2026-12-21T10:00:00+00:00",
  data: { to: ["nobody-here@example.invalid"], bounce: { type: "Permanent" } },
});

function signature(id: string, timestamp: string, body: string, key = KEY): string {
  const digest = createHmac("sha256", key).update(`${id}.${timestamp}.${body}`).digest("base64");
  return `v1,${digest}`;
}

function now(): string {
  return String(Math.floor(Date.now() / 1000));
}

function deliver(
  body: string,
  options: { id?: string; timestamp?: string; signed?: string | null; path?: string } = {},
): Promise<Response> {
  const id = options.id ?? `msg_${randomUUID()}`;
  const timestamp = options.timestamp ?? now();
  const headers: Record<string, string> = {
    "content-type": "application/json",
    "svix-id": id,
    "svix-timestamp": timestamp,
  };
  const signed = options.signed === undefined ? signature(id, timestamp, body) : options.signed;
  if (signed !== null) headers["svix-signature"] = signed;
  // A browser's header is not sent: this is a provider's server, which has no session.
  return validatingFetch(new URL(options.path ?? PATH, applicationAddress()), {
    method: "POST",
    headers,
    body,
  });
}

describe("receiving a provider's events", () => {
  it("CONF-HOOKS-001: answers 200 to a correctly signed event, with no session and no CSRF proof", async () => {
    const response = await deliver(EVENT_BODY);

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ received: true });
  });

  it("CONF-HOOKS-002: refuses a missing, wrong or foreign signature with 401 and the code unauthenticated", async () => {
    const id = `msg_${randomUUID()}`;
    const timestamp = now();
    const wrongKey = Buffer.from("another-key");
    const refusals = [
      await deliver(EVENT_BODY, { id, timestamp, signed: null }),
      await deliver(EVENT_BODY, { id, timestamp, signed: "v1,AAAA" }),
      await deliver(EVENT_BODY, {
        id,
        timestamp,
        signed: signature(id, timestamp, EVENT_BODY, wrongKey),
      }),
      // The signature of another body.
      await deliver(EVENT_BODY, { id, timestamp, signed: signature(id, timestamp, "{}") }),
    ];

    for (const response of refusals) {
      expect(response.status).toBe(401);
      expect((await response.json()).code).toBe("unauthenticated");
    }
  });

  it("CONF-HOOKS-003: refuses a timestamp more than five minutes from now, in either direction", async () => {
    for (const offset of [-10 * 60, 10 * 60]) {
      const timestamp = String(Math.floor(Date.now() / 1000) + offset);

      const response = await deliver(EVENT_BODY, { timestamp });

      expect(response.status).toBe(401);
    }
  });

  it("CONF-HOOKS-005: answers 200 to the same event sent again, and to an event type it does not process", async () => {
    const id = `msg_${randomUUID()}`;
    const first = await deliver(EVENT_BODY, { id });
    const again = await deliver(EVENT_BODY, { id });
    const other = await deliver(JSON.stringify({ type: "email.delivered", data: { to: [] } }));

    expect([first.status, again.status, other.status]).toEqual([200, 200, 200]);
  });

  it("CONF-HOOKS-006: answers 404 for a provider that is not known", async () => {
    const response = await deliver(EVENT_BODY, { path: "/api/webhooks/nobody" });

    expect(response.status).toBe(404);
    expect((await response.json()).code).toBe("not_found");
  });

  it("CONF-HOOKS-007: refuses a body over the limit with 413 before checking anything else", async () => {
    const response = await plainFetch(PATH, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: "x".repeat(300 * 1024),
    });

    expect(response.status).toBe(413);
    expect((await response.json()).code).toBe("payload_too_large");
  });
});
