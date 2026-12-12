// The API client the application uses (ADR-0029). `generated/` is written by
// `mise run generate:client` and never edited; this file is the one place that configures it,
// so every call carries the request identifier (ADR-0050, C10).
import { client } from "./generated/client.gen";
import { addRequestId } from "./request-id";

// A module runs once, so the interceptor is registered once however many files import it.
client.interceptors.request.use((request) => addRequestId(request, crypto.randomUUID()));

export * from "./generated";
export * from "./generated/@tanstack/react-query.gen";
export { REQUEST_ID_HEADER } from "./request-id";
