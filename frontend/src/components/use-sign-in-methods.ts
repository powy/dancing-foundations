import { queryOptions, useQuery } from "@tanstack/react-query";
import { accountSignInMethodsList } from "@/lib/api";

async function readMethods() {
  const { data } = await accountSignInMethodsList();
  if (data === undefined) {
    throw new Error("unexpected answer");
  }
  return data.methods;
}

export const methodsOptions = queryOptions({ queryKey: ["sign-in-methods"], queryFn: readMethods });

export function useSignInMethods() {
  return useQuery(methodsOptions);
}
