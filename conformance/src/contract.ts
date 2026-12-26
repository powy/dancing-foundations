// The committed files of `contract/`, read as data. The suite imports no backend code: this is
// the one place that reads the contract (ADR-0124, rule 1).
import { readFileSync } from "node:fs";

export type JsonObject = { [key: string]: unknown };

export type Operation = {
  operationId: string;
  responses: { [status: string]: { content?: { [mediaType: string]: { schema?: JsonObject } } } };
};

export type OpenApiDocument = {
  components: JsonObject;
  paths: { [path: string]: { [method: string]: Operation } };
};

export type ProblemCodes = {
  codes: { [code: string]: { status: number; type: string; params: JsonObject } };
  field_codes: { [code: string]: { params: JsonObject } };
};

export function readContractFile<T>(name: string): T {
  return JSON.parse(readFileSync(new URL(`../../contract/${name}`, import.meta.url), "utf-8")) as T;
}

export const openApiDocument = readContractFile<OpenApiDocument>("openapi.json");
/** The operators' API, which another process serves at another address (ADR-0114). */
export const operatorApiDocument = readContractFile<OpenApiDocument>("openapi-operator.json");
export const problemCodes = readContractFile<ProblemCodes>("problem-codes.json");
