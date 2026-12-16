import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { problemFaults } from "../src/problem.js";
import { INVALID_INPUTS } from "./invalid-inputs.js";

type Entry = { location: (string | number)[]; code: string };

// `errors` is unordered (CONF-ERR-004): a set of location and code.
const asSet = (entries: Entry[]): string[] =>
  entries.map(({ location, code }) => `${JSON.stringify(location)} ${code}`).sort();

describe("the table of invalid inputs", () => {
  for (const row of INVALID_INPUTS) {
    it(`${row.rule}: ${row.title} (${row.method} ${row.path})`, async () => {
      const response = await plainFetch(row.path, { method: row.method });
      const body = (await response.json()) as { code: string; errors: Entry[] };

      expect(response.status).toBe(row.status);
      expect(body.code).toBe(row.code);
      expect(asSet(body.errors)).toEqual(asSet(row.errors));
      expect(problemFaults(response.status, response.headers.get("content-type"), body)).toEqual(
        [],
      );
      if (row.allow !== undefined) expect(response.headers.get("allow")).toBe(row.allow);
    });
  }
});

describe("the error format", () => {
  it("CONF-ERR-001: an error is application/problem+json with exactly the problem members and the HTTP status", async () => {
    const response = await plainFetch("/api/does-not-exist");
    const body = (await response.json()) as Record<string, unknown>;

    expect(response.headers.get("content-type")).toBe("application/problem+json");
    expect(Object.keys(body).sort()).toEqual([
      "code",
      "errors",
      "params",
      "request_id",
      "status",
      "title",
      "type",
    ]);
    expect(body.status).toBe(response.status);
    expect(body.request_id).toBe(response.headers.get("x-request-id"));
  });

  it("CONF-ERR-002: the code is listed, type is the code with dashes, params are the code's", async () => {
    const response = await plainFetch("/api/config?unknown_one=1");
    const body = (await response.json()) as { code: string; type: string };

    expect(body.type).toBe(`/problems/${body.code.replaceAll("_", "-")}`);
    expect(problemFaults(response.status, response.headers.get("content-type"), body)).toEqual([]);
  });

  it("CONF-ERR-002: a document with an unlisted code is refused by the check itself", () => {
    const body = {
      type: "/problems/made-up",
      title: "Made up",
      status: 404,
      code: "made_up",
      params: {},
      errors: [],
      request_id: "x",
    };

    expect(problemFaults(404, "application/problem+json", body)).toEqual([
      "code made_up is not in the registry",
    ]);
  });

  it("CONF-ERR-010: no submitted value is in an error response", async () => {
    const response = await plainFetch("/api/config?unknown_one=submitted-value-4f9a2c");

    expect(response.status).toBe(422);
    expect(await response.text()).not.toContain("submitted-value-4f9a2c");
  });
});
