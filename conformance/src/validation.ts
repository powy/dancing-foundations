// Schemas of the committed documents, compiled once with Ajv (ADR-0212).
import { Ajv2020, type ValidateFunction } from "ajv/dist/2020.js";
import type { JsonObject } from "./contract.js";

// `components` is a document's own keyword, kept so that `#/components/schemas/X` resolves
// inside each compiled schema; strict mode stays on for everything else.
const validator = new Ajv2020({ strict: true, allErrors: true, validateFormats: false });
validator.addKeyword("components");
validator.addKeyword("discriminator");

const compiled = new Map<string, ValidateFunction>();

/** Validate `value` against `schema`, of the document that holds `components`; return the problems, empty when valid. */
export function schemaProblems(
  key: string,
  components: JsonObject,
  schema: JsonObject,
  value: unknown,
): string[] {
  let validate = compiled.get(key);
  if (validate === undefined) {
    validate = validator.compile({ components, ...schema });
    compiled.set(key, validate);
  }
  if (validate(value)) return [];
  return (validate.errors ?? []).map((error) => `${error.instancePath || "/"} ${error.message}`);
}
