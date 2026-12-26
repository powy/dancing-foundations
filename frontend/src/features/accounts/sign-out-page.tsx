import { useMutation, useQueryClient } from "@tanstack/react-query";
import { HomeLink } from "@/components/home-link";
import { Button } from "@/components/ui/button";
import { authSignOut } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";

async function signOut(): Promise<void> {
  const { response } = await authSignOut();
  if (response?.status !== 204) {
    throw new Error("unexpected answer");
  }
}

export function SignOutPage() {
  const queryClient = useQueryClient();
  const out = useMutation({
    mutationFn: signOut,
    // Nothing read for another session stays in the cache (ADR-0024).
    onSuccess: () => queryClient.clear(),
  });
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.signout_title()}</h1>
      {out.isSuccess ? (
        <p role="status" className="mt-4">
          {m.signout_done()}
        </p>
      ) : (
        <>
          {out.isError && (
            <p role="alert" className="mt-4">
              {m.accounts_failed()}
            </p>
          )}
          <Button className="mt-4" disabled={out.isPending} onClick={() => out.mutate()}>
            {m.signout_submit()}
          </Button>
        </>
      )}
      <HomeLink />
    </main>
  );
}
