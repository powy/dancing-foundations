import { organizationCreate } from "@app/api-client";
import { withSession } from "../src/account.js";

/** An organization the account creates; the cases of this folder start from one. */
export async function createdBy(cookie: string, name: string) {
  const { response, data } = await organizationCreate({
    body: { name },
    headers: withSession(cookie),
  });
  if (response?.status !== 201 || data === undefined) {
    throw new Error(`creating an organization answered ${response?.status}`);
  }
  return data;
}
