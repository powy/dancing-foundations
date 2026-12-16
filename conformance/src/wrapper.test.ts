import { describe, expect, it } from "vitest";
import { responseFaults } from "./wrapper.js";

const url = (path: string): URL => new URL(path, "https://localhost");
const PROBLEM = "application/problem+json";
const problem = (code: string, status: number, type: string) =>
  JSON.stringify({ type, title: "t", status, code, params: {}, errors: [], request_id: "r" });

// The wrapper is what makes every case a check of the document, so it is checked on its own:
// each fault below is one it must refuse, seen on a made-up exchange.
describe("the response wrapper", () => {
  it("accepts a declared status with a body valid for its schema", () => {
    const body = JSON.stringify({ flags: {}, enabled_languages: ["en"] });

    expect(responseFaults("GET", url("/api/config"), 200, "application/json", body)).toEqual([]);
  });

  it("refuses a body that breaks the schema of a declared status", () => {
    const body = JSON.stringify({ flags: {}, enabled_languages: "en" });

    expect(responseFaults("GET", url("/api/config"), 200, "application/json", body)).not.toEqual(
      [],
    );
  });

  it("refuses a success status the operation does not declare", () => {
    expect(responseFaults("GET", url("/api/config"), 201, "application/json", "{}")).toEqual([
      "status 201 is not declared for GET /api/config",
    ]);
  });

  it("refuses a media type the status does not declare", () => {
    expect(responseFaults("GET", url("/healthz"), 200, "text/html", "<p>")).toEqual([
      "media type text/html is not declared for status 200",
    ]);
  });

  it("accepts an undeclared error that is a problem with a listed code", () => {
    const body = problem("not_found", 404, "/problems/not-found");

    expect(responseFaults("GET", url("/api/nothing"), 404, PROBLEM, body)).toEqual([]);
  });

  it("refuses an undeclared error that is not a problem document", () => {
    expect(
      responseFaults("GET", url("/api/nothing"), 404, "application/json", '{"detail":"Not Found"}'),
    ).toEqual([`content type application/json is not ${PROBLEM}`]);
  });

  it("refuses a problem whose type does not follow its code", () => {
    const body = problem("not_found", 404, "/problems/other");

    expect(responseFaults("GET", url("/api/nothing"), 404, PROBLEM, body)).toEqual([
      "type /problems/other is not /problems/not-found",
    ]);
  });

  it("refuses a problem with an unlisted code or a code of another status", () => {
    expect(
      responseFaults("GET", url("/x"), 404, PROBLEM, problem("nope", 404, "/problems/nope")),
    ).toEqual(["code nope is not in the registry"]);
    expect(
      responseFaults(
        "GET",
        url("/x"),
        409,
        PROBLEM,
        problem("not_found", 409, "/problems/not-found"),
      ),
    ).toEqual(["code not_found is for status 404"]);
  });

  it("refuses parameters the code does not list", () => {
    const body = JSON.parse(problem("not_found", 404, "/problems/not-found"));
    body.params = { limit: 3 };

    expect(responseFaults("GET", url("/x"), 404, PROBLEM, JSON.stringify(body))).not.toEqual([]);
  });

  it("refuses an entry of errors with a member the format does not have", () => {
    const body = JSON.parse(problem("validation_failed", 422, "/problems/validation-failed"));
    body.errors = [{ location: ["query", "x"], code: "unknown_parameter", params: {}, input: "v" }];

    expect(responseFaults("GET", url("/x"), 422, PROBLEM, JSON.stringify(body))).toEqual([
      "an entry of errors has the members code, input, location, params",
    ]);
  });
});
