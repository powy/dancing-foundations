// The generated API client (ADR-0029, ADR-0102). `generated/` is written by
// `mise run generate:client` and never edited. An application does not import this package
// directly: it goes through its own wrapper, which adds what every request carries (for the web
// application, `frontend/src/lib/api/`).
export * from "./generated";
export * from "./generated/@tanstack/react-query.gen";
export { client } from "./generated/client.gen";
export { zAuthReauthenticateCodeCompleteBody, zReadiness } from "./generated/zod.gen";
