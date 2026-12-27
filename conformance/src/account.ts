// What a case needs to hold an account: the link in the email it is sent, a session cookie kept by
// hand (Node's `fetch` has no cookie jar), and requests made with that cookie. The suite is told
// the address of the mail catcher and nothing else (CTR-R24).
import { authSignIn, authSignUp, authSignUpComplete } from "@app/api-client";
import { applicationAddress } from "./wrapper.js";

export const PHRASE = "correct-horse-battery-staple-7";

/** The proof a browser's request that changes state carries (another client's: `CONF-MOBILE-013`). */
export function proofHeaders(): { Origin: string; "X-CSRF-Protection": string } {
  return { Origin: new URL(applicationAddress()).origin, "X-CSRF-Protection": "1" };
}

/** An address no other case uses, so the one email a case waits for is its own. */
export function newAddress(): string {
  return `person-${crypto.randomUUID()}@example.org`;
}

function mailUrl(): string {
  const address = process.env.MAILPIT_URL;
  if (address === undefined || address === "") {
    throw new Error("MAILPIT_URL is not set: run the suite with `mise run conformance`");
  }
  return address;
}

type Found = { messages?: { ID: string }[] };
type Message = {
  Text: string;
  Subject: string;
  To: { Address: string }[];
};

/** What a case checks of an email: who it went to, its subject, and its text. */
export type Mail = { recipients: string[]; subject: string; text: string };

const LINKS = {
  signUp: /https:\/\/\S+\/signup\/complete#token=([A-Za-z0-9_-]{43})/,
  providerSignUp: /https:\/\/\S+\/signup\/provider#token=([A-Za-z0-9_-]{43})/,
  passwordReset: /https:\/\/\S+\/reset-password#token=([A-Za-z0-9_-]{43})/,
  emailChange: /https:\/\/\S+\/confirm-email#token=([A-Za-z0-9_-]{43})/,
  invitation: /https:\/\/\S+\/invite#token=([A-Za-z0-9_-]{43})/,
};

export async function sleep(milliseconds: number): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, milliseconds));
}

/** The first email sent to `address` that holds a link of `kind`, with its token; the worker sends it after the request commits. */
export async function mailWithLink(
  address: string,
  kind: keyof typeof LINKS,
): Promise<Mail & { token: string }> {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    const search = await fetch(
      `${mailUrl()}/api/v1/search?query=${encodeURIComponent(`to:${address}`)}`,
    );
    const found = (await search.json()) as Found;
    for (const { ID } of found.messages ?? []) {
      const message = (await (await fetch(`${mailUrl()}/api/v1/message/${ID}`)).json()) as Message;
      // The catcher's search finds an address inside another (`x-ada@a.org` for `ada@a.org`).
      if (!message.To.some((recipient) => recipient.Address === address)) continue;
      const token = message.Text.match(LINKS[kind])?.[1];
      if (token !== undefined) {
        return {
          token,
          subject: message.Subject,
          text: message.Text,
          recipients: message.To.map((recipient) => recipient.Address),
        };
      }
    }
    await sleep(250);
  }
  throw new Error(`no ${kind} email for ${address} in the mail catcher`);
}

/** The token of the first email sent to `address` that holds a link of `kind`. */
export async function tokenInMail(address: string, kind: keyof typeof LINKS): Promise<string> {
  return (await mailWithLink(address, kind)).token;
}

/** Every email sent to `address` so far, oldest first. */
export async function mailsTo(address: string): Promise<Mail[]> {
  const search = await fetch(
    `${mailUrl()}/api/v1/search?query=${encodeURIComponent(`to:${address}`)}`,
  );
  const found = (await search.json()) as Found;
  const mails: Mail[] = [];
  for (const { ID } of [...(found.messages ?? [])].reverse()) {
    const message = (await (await fetch(`${mailUrl()}/api/v1/message/${ID}`)).json()) as Message;
    if (!message.To.some((recipient) => recipient.Address === address)) continue;
    mails.push({
      subject: message.Subject,
      text: message.Text,
      recipients: message.To.map((recipient) => recipient.Address),
    });
  }
  return mails;
}

/** The number of emails sent to `address` so far. */
export async function mailCount(address: string): Promise<number> {
  return (await mailsTo(address)).length;
}

/** Wait until `address` has received `count` emails, so a case that expects none has waited as long as one that expects one. */
export async function waitForMail(address: string, count: number): Promise<void> {
  const deadline = Date.now() + 30_000;
  while ((await mailCount(address)) < count) {
    if (Date.now() > deadline) throw new Error(`fewer than ${count} emails for ${address}`);
    await sleep(250);
  }
}

/** The `name=value` pair of the session cookie a response sets, or `undefined`. */
export function sessionCookieOf(response: Response | undefined): string | undefined {
  const lines = response?.headers.getSetCookie() ?? [];
  const line = lines.find(
    (entry) => entry.startsWith("__Host-session=") && !/Max-Age=0/i.test(entry),
  );
  return line?.split(";")[0];
}

/** The token inside the `name=value` pair of a session cookie. */
export const tokenOf = (cookie: string): string => cookie.slice(cookie.indexOf("=") + 1);

export type Account = { email: string; password: string; accountId: string; cookie: string };

/** Sign up through the link in the email, and keep the session the completion starts. */
export async function signUpAccount(email = newAddress()): Promise<Account> {
  await authSignUp({ body: { email }, headers: proofHeaders() });
  const token = await tokenInMail(email, "signUp");
  const { response, data } = await authSignUpComplete({
    body: { token, password: PHRASE, terms_version: "1" },
    headers: proofHeaders(),
  });
  const cookie = sessionCookieOf(response);
  if (response?.status !== 201 || cookie === undefined || data === undefined) {
    throw new Error(`sign-up of ${email} answered ${response?.status}`);
  }
  return { email, password: PHRASE, accountId: data.account_id, cookie };
}

/** Sign in again, optionally carrying a session, and return the cookie the answer sets. */
export async function signInAgain(
  account: Account,
  carrying?: string,
): Promise<{ response: Response | undefined; cookie: string | undefined; data: unknown }> {
  const { response, data } = await authSignIn({
    body: { email: account.email, password: account.password },
    headers: { ...proofHeaders(), ...(carrying === undefined ? {} : { Cookie: carrying }) },
  });
  return { response, cookie: sessionCookieOf(response), data };
}

/** The headers of a request that changes state, made with a session. */
export function withSession(cookie: string): { [name: string]: string } {
  return { ...proofHeaders(), Cookie: cookie };
}
