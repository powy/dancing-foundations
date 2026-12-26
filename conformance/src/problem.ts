// What an error response must be: CONF-ERR-001 and CONF-ERR-002, from `problem-codes.json`.
import { type JsonObject, openApiDocument, problemCodes } from "./contract.js";
import { schemaProblems } from "./validation.js";

export const PROBLEM_MEDIA_TYPE = "application/problem+json";
const PROBLEM_MEMBERS = ["code", "errors", "params", "request_id", "status", "title", "type"];

function isObject(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function paramsProblems(key: string, params: unknown, schema: JsonObject): string[] {
  const { components } = openApiDocument;
  return schemaProblems(`params:${key}`, components, schema, params).map(
    (problem) => `${key}: ${problem}`,
  );
}

/** The faults of an error response, empty when it is a valid problem document. */
export function problemFaults(status: number, contentType: string | null, body: unknown): string[] {
  if (contentType?.split(";")[0]?.trim() !== PROBLEM_MEDIA_TYPE) {
    return [`content type ${contentType} is not ${PROBLEM_MEDIA_TYPE}`];
  }
  if (!isObject(body)) return ["the body is not a JSON object"];
  const members = Object.keys(body).sort();
  if (members.join() !== PROBLEM_MEMBERS.join()) {
    return [`members are ${members.join(", ")}, not ${PROBLEM_MEMBERS.join(", ")}`];
  }
  const faults: string[] = [];
  if (body.status !== status) faults.push(`status member ${String(body.status)} is not ${status}`);
  const code = typeof body.code === "string" ? body.code : "";
  const known = problemCodes.codes[code];
  if (known === undefined) return [...faults, `code ${code} is not in the registry`];
  if (known.status !== status) faults.push(`code ${code} is for status ${known.status}`);
  if (body.type !== known.type) faults.push(`type ${String(body.type)} is not ${known.type}`);
  faults.push(...paramsProblems(code, body.params, known.params));
  if (!Array.isArray(body.errors)) return [...faults, "errors is not a list"];
  for (const entry of body.errors) {
    const field = isObject(entry) ? problemCodes.field_codes[String(entry.code)] : undefined;
    if (!isObject(entry) || field === undefined) {
      faults.push(`an entry of errors has no listed code: ${JSON.stringify(entry)}`);
    } else if (Object.keys(entry).sort().join() !== "code,location,params") {
      faults.push(`an entry of errors has the members ${Object.keys(entry).sort().join(", ")}`);
    } else {
      faults.push(...paramsProblems(String(entry.code), entry.params, field.params));
    }
  }
  return faults;
}
