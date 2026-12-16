import { describe, expect, it } from "vitest";
import { addCsrfHeader, CSRF_HEADER } from "./csrf";

describe("the CSRF header", () => {
  for (const method of ["POST", "PUT", "PATCH", "DELETE", "post"]) {
    it(`is added to a ${method} request`, () => {
      const request = addCsrfHeader(new Request("http://localhost/api/x", { method }));

      expect(request.headers.get(CSRF_HEADER)).toBe("1");
    });
  }

  for (const method of ["GET", "HEAD", "OPTIONS"]) {
    it(`is not added to a ${method} request`, () => {
      const request = addCsrfHeader(new Request("http://localhost/api/x", { method }));

      expect(request.headers.has(CSRF_HEADER)).toBe(false);
    });
  }
});
