import { describe, expect, it } from "vitest";
import { addRequestId, REQUEST_ID_HEADER } from "./request-id";

describe("the request identifier", () => {
  it("is added to a request that has none", () => {
    const request = addRequestId(new Request("http://localhost/healthz"), "abcdefgh-1234");

    expect(request.headers.get(REQUEST_ID_HEADER)).toBe("abcdefgh-1234");
  });

  it("is kept when the request already has one", () => {
    const request = new Request("http://localhost/healthz", {
      headers: { [REQUEST_ID_HEADER]: "chosen-by-caller" },
    });

    expect(addRequestId(request, "abcdefgh-1234").headers.get(REQUEST_ID_HEADER)).toBe(
      "chosen-by-caller",
    );
  });
});
