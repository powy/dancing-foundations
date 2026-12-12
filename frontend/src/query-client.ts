import { QueryClient } from "@tanstack/react-query";

// ADR-0024: no retry on a 4xx answer will be added with the API client; until then
// a failed query is reported at once.
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
  });
}
