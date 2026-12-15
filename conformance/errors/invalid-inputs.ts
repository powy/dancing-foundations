// The table of invalid inputs and the answer each must get (CTR-R10): one fault at a time for a
// shape error, so each row says which rule it proves. Rows for a body (malformed JSON, another
// media type, a wrong type, a missing or unknown field, a broken constraint: CONF-ERR-003 to
// CONF-ERR-008) are added with the first route that reads a body; none exists yet.
export type InvalidInput = {
  rule: string;
  title: string;
  method: string;
  path: string;
  status: number;
  code: string;
  // `errors` is unordered: compared as a set of location and code (CONF-ERR-004).
  errors: { location: (string | number)[]; code: string }[];
  allow?: string;
};

export const INVALID_INPUTS: InvalidInput[] = [
  {
    rule: "CONF-ERR-009",
    title: "one unknown query parameter is one entry",
    method: "GET",
    path: "/api/config?unknown_one=1",
    status: 422,
    code: "validation_failed",
    errors: [{ location: ["query", "unknown_one"], code: "unknown_parameter" }],
  },
  {
    rule: "CONF-ERR-009",
    title: "every unknown query parameter is an entry, in any order",
    method: "GET",
    path: "/api/config?unknown_two=1&unknown_one=2",
    status: 422,
    code: "validation_failed",
    errors: [
      { location: ["query", "unknown_one"], code: "unknown_parameter" },
      { location: ["query", "unknown_two"], code: "unknown_parameter" },
    ],
  },
  {
    rule: "CONF-ERR-011",
    title: "a route that does not exist is not_found",
    method: "GET",
    path: "/api/does-not-exist",
    status: 404,
    code: "not_found",
    errors: [],
  },
  {
    rule: "CONF-ERR-011",
    title: "a method the route does not allow is method_not_allowed, with Allow",
    method: "POST",
    path: "/healthz",
    status: 405,
    code: "method_not_allowed",
    errors: [],
    allow: "GET",
  },
];
