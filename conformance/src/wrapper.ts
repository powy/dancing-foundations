// The one request wrapper (CTR-R26, ADR-0124 rule 3): every response is checked against the
// committed document before a test sees it. Declared status; body valid for its schema; an
// error is `application/problem+json` with a listed code.
import { client } from "@app/api-client";
import {
  type JsonObject,
  type Operation,
  openApiDocument,
  operatorApiDocument,
} from "./contract.js";
import { problemFaults } from "./problem.js";
import { schemaProblems } from "./validation.js";

export class ContractViolation extends Error {}

// The generated client catches what its `fetch` throws and returns it as `error`, so a violation
// is also kept here, and `setup.ts` fails the test that caused it, whatever the client did.
export const violations: ContractViolation[] = [];

/** The address of the application, and nothing else: the suite is told where it runs. */
export function applicationAddress(): string {
  const address = process.env.CONFORMANCE_BASE_URL;
  if (address === undefined || address === "") {
    throw new Error("CONFORMANCE_BASE_URL is not set: run the suite with `mise run conformance`");
  }
  return address;
}

function templateToPattern(template: string): RegExp {
  const escaped = template.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{[^}]+\}/g, "[^/]+");
  return new RegExp(`^${escaped}$`);
}

// The two documents share no path: the operators' are all under `/api/operator`.
const templates = [openApiDocument, operatorApiDocument].flatMap(({ paths, components }) =>
  Object.entries(paths).map(([path, operations]) => ({
    operations,
    components,
    pattern: templateToPattern(path),
  })),
);

type Declared = { operation: Operation; components: JsonObject };

function findOperation(method: string, pathname: string): Declared | undefined {
  const template = templates.find(({ pattern }) => pattern.test(pathname));
  const operation = template?.operations[method.toLowerCase()];
  return template === undefined || operation === undefined
    ? undefined
    : { operation, components: template.components };
}

function declaredFaults(
  { operation, components }: Declared,
  status: number,
  mediaType: string,
  body: unknown,
): string[] {
  const declared = operation.responses[String(status)];
  if (declared === undefined)
    return [`status ${status} is not declared for ${operation.operationId}`];
  const content = declared.content;
  if (content === undefined) return body === "" ? [] : ["a body came where none is declared"];
  const schema = content[mediaType]?.schema;
  if (content[mediaType] === undefined) {
    return [`media type ${mediaType} is not declared for status ${status}`];
  }
  if (schema === undefined) return [];
  const key = `${operation.operationId}:${status}:${mediaType}`;
  return schemaProblems(key, components, schema as JsonObject, body);
}

/** Return the faults of one exchange, empty when the response is what the document declares. */
export function responseFaults(
  method: string,
  url: URL,
  status: number,
  contentType: string | null,
  text: string,
): string[] {
  const found = findOperation(method, url.pathname);
  const mediaType = contentType?.split(";")[0]?.trim() ?? "";
  let body: unknown = text;
  if (mediaType.endsWith("json")) {
    try {
      body = JSON.parse(text);
    } catch {
      return ["the body is not valid JSON"];
    }
  }
  if (found?.operation.responses[String(status)] !== undefined) {
    const faults = declaredFaults(found, status, mediaType, body);
    // A declared error that carries a `code` is a problem document and must use a listed one;
    // `/readyz`'s 503 declares its own body and is held to that schema only.
    const isProblem = status >= 400 && typeof body === "object" && body !== null && "code" in body;
    return isProblem ? [...faults, ...problemFaults(status, contentType, body)] : faults;
  }
  if (status >= 400) return problemFaults(status, contentType, body);
  return [`status ${status} is not declared for ${method} ${url.pathname}`];
}

/** `fetch`, refusing any response that breaks the contract. */
export async function validatingFetch(
  input: Request | string | URL,
  init?: RequestInit,
): Promise<Response> {
  const request = new Request(input, init);
  const response = await fetch(request);
  const text = await response.clone().text();
  const faults = responseFaults(
    request.method,
    new URL(request.url),
    response.status,
    response.headers.get("content-type"),
    text,
  );
  if (faults.length > 0) {
    const violation = new ContractViolation(
      `${request.method} ${request.url} -> ${response.status}: ${faults.join("; ")}`,
    );
    violations.push(violation);
    throw violation;
  }
  return response;
}

/** Point the generated client at the application, through the validating wrapper. */
export function configureClient(): void {
  client.setConfig({ baseUrl: applicationAddress(), fetch: validatingFetch });
}
