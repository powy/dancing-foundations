import { queryOptions, useQuery } from "@tanstack/react-query";
import { type AccountResponse, accountGet } from "@/lib/api";

// What reading the account came to: a signed-out visitor is a value, a failure is thrown
// (ADR-0091).
export type AccountRead = { kind: "account"; account: AccountResponse } | { kind: "signed_out" };

async function readAccount(): Promise<AccountRead> {
  const { data, response } = await accountGet();
  if (data !== undefined) {
    return { kind: "account", account: data };
  }
  if (response?.status === 401) {
    return { kind: "signed_out" };
  }
  throw new Error("unexpected answer");
}

const accountOptions = queryOptions({ queryKey: ["account"], queryFn: readAccount });

export function useAccount() {
  return useQuery(accountOptions);
}

// For a page that acts on who is signed in: always asked again, since a sign-in or a sign-out may
// have happened since the cache was filled. `isFetchedAfterMount` tells when the answer is there.
export function useFreshAccount() {
  return useQuery({ ...accountOptions, refetchOnMount: "always" });
}
