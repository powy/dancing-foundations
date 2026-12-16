import { configGet } from "@app/api-client";
import { describe, expect, it } from "vitest";

describe("GET /api/config", () => {
  it("CONF-CONFIG-001: answers without a credential, with flags and the configured languages in order", async () => {
    const { data, response } = await configGet();

    expect(response?.status).toBe(200);
    expect(response?.headers.get("cache-control")).toBe("no-cache");
    expect(Object.keys(data ?? {}).sort()).toEqual(["enabled_languages", "flags"]);
    // `contract/conformance.env` sets ENABLED_LOCALES=en,fr.
    expect(data?.enabled_languages).toEqual(["en", "fr"]);
    expect(Object.values(data?.flags ?? {}).every((value) => typeof value === "boolean")).toBe(
      true,
    );
  });

  it("CONF-CONFIG-002: carries nothing of the settings but those two lists", async () => {
    const { data } = await configGet();
    const text = JSON.stringify(data);

    for (const secret of ["://", "password", "APP_", "smtp"]) {
      expect(text.toLowerCase()).not.toContain(secret.toLowerCase());
    }
  });
});
