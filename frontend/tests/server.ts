import { setupServer } from "msw/node";

// The network-level mock of the API (ADR-0033). A test adds its handlers with `server.use`;
// a call no handler answers fails the test (`tests/setup.ts`).
export const server = setupServer();
