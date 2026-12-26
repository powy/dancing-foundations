import { describe, expect, it } from "vitest";
import {
  acceptAndEnroll,
  authenticatorCode,
  cookieSetBy,
  enrollOperator,
  giveCode,
  givePassword,
  openSession,
  PENDING,
  readSession,
  refusalOf,
  resetAccess,
  WITH_INVITATIONS,
} from "../src/operators.js";
import { startInFreshWindow } from "../src/windows.js";

const WINDOW_SECONDS = 900;

describe("the reset of an operator's access", () => {
  it(
    "CONF-OPS-024: ends the session, the password and the factors, and the new invitation enrolls again",
    async () => {
      await startInFreshWindow(WINDOW_SECONDS);
      const before = await enrollOperator();
      const [used = "", unused = ""] = before.recoveryCodes;
      const session = await openSession(before, used);

      const invitation = await resetAccess(before.email);

      expect(await refusalOf(await readSession({ Cookie: session }))).toMatchObject({
        status: 401,
        body: { code: "operator_session_required" },
      });
      expect(await refusalOf(await givePassword(before.email))).toMatchObject({
        status: 401,
        cookies: [],
        body: { code: "unauthenticated" },
      });

      const after = await acceptAndEnroll(invitation);

      // The same password again: what is refused now is the factors from before.
      const pending = cookieSetBy(await givePassword(after.email), PENDING);
      for (const [kind, code] of [
        ["totp", authenticatorCode(before.secret, 1)],
        ["recovery_code", unused],
      ] as const) {
        expect(await refusalOf(await giveCode(pending, kind, code))).toMatchObject({
          status: 403,
          cookies: [],
          body: { code: "incorrect_second_factor" },
        });
      }
      const [fresh = ""] = after.recoveryCodes;
      expect((await giveCode(pending, "recovery_code", fresh)).status).toBe(200);
    },
    WITH_INVITATIONS,
  );
});
