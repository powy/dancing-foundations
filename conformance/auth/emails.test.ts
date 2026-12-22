import { authPasswordReset, authSignUp } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { mailsTo, mailWithLink, proofHeaders, signUpAccount, waitForMail } from "../src/account.js";
import { subjectIn } from "../src/emails.js";

// What a person receives (C02, ADR-0076, CTR-R23): who the email goes to, in which language, with
// which subject, and the form of its link. The subjects come from the shared catalogs of
// `contract/emails/`, so a backend that words one differently fails here.
const SIGN_UP_SUBJECT = "Confirm your email address for %(application)s";
const EXISTS_SUBJECT = "You already have an account at %(application)s";
const RESET_SUBJECT = "Reset your password for %(application)s";

function newAddress(): string {
  return `person-${crypto.randomUUID()}@example.org`;
}

describe("the sign-up email", () => {
  for (const language of ["en", "fr"]) {
    it(`CONF-AUTH-031: goes to the normalized address in ${language}, with the subject of its catalog and a link of the contract`, async () => {
      const address = newAddress();

      await authSignUp({
        body: { email: ` ${address.toUpperCase()} `, language },
        headers: proofHeaders(),
      });

      const mail = await mailWithLink(address, "signUp");
      expect(mail.recipients).toEqual([address]);
      expect(mail.subject).toBe(subjectIn(language, SIGN_UP_SUBJECT));
      expect(mail.text).toMatch(/https:\/\/\S+\/signup\/complete#token=[A-Za-z0-9_-]{43}/);
    });
  }

  it("CONF-AUTH-031: is in English when no language is asked", async () => {
    const address = newAddress();

    await authSignUp({ body: { email: address }, headers: proofHeaders() });

    expect((await mailWithLink(address, "signUp")).subject).toBe(subjectIn("en", SIGN_UP_SUBJECT));
  });

  it("CONF-AUTH-031: tells an address that has an account so, with no link, and not as a sign-up email", async () => {
    const account = await signUpAccount();
    await waitForMail(account.email, 1);

    await authSignUp({ body: { email: account.email, language: "fr" }, headers: proofHeaders() });

    await waitForMail(account.email, 2);
    const mails = await mailsTo(account.email);
    const notice = mails[1];
    expect(notice?.recipients).toEqual([account.email]);
    expect(notice?.subject).toBe(subjectIn("fr", EXISTS_SUBJECT));
    expect(notice?.text).not.toMatch(/#token=/);
  });
});

describe("the password reset email", () => {
  for (const language of ["en", "fr"]) {
    it(`CONF-AUTH-032: goes to the account's address in ${language}, with the subject of its catalog and a link of the contract`, async () => {
      const account = await signUpAccount();

      await authPasswordReset({
        body: { email: ` ${account.email.toUpperCase()}`, language },
        headers: proofHeaders(),
      });

      const mail = await mailWithLink(account.email, "passwordReset");
      expect(mail.recipients).toEqual([account.email]);
      expect(mail.subject).toBe(subjectIn(language, RESET_SUBJECT));
      expect(mail.text).toMatch(/https:\/\/\S+\/reset-password#token=[A-Za-z0-9_-]{43}/);
    });
  }

  it("CONF-AUTH-032: sends nothing to an address that has no account", async () => {
    const address = newAddress();
    const account = await signUpAccount();

    await authPasswordReset({ body: { email: address }, headers: proofHeaders() });
    // An email the worker sends is sent in the order it was queued: once the next one is there,
    // the one for the unknown address would have been.
    await authPasswordReset({ body: { email: account.email }, headers: proofHeaders() });
    await mailWithLink(account.email, "passwordReset");

    expect(await mailsTo(address)).toEqual([]);
  });
});
