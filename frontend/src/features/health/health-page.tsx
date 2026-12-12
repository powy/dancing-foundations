import { useQuery } from "@tanstack/react-query";
import { getLivenessOptions, getReadinessOptions } from "@/lib/api";

type State = "loading" | "ok" | "failed";

function stateOf(query: { isPending: boolean; isError: boolean }): State {
  if (query.isPending) {
    return "loading";
  }
  return query.isError ? "failed" : "ok";
}

// Visible text is written directly until the translation catalog arrives (ADR-0076).
export function HealthPage() {
  const liveness = useQuery(getLivenessOptions());
  const readiness = useQuery(getReadinessOptions());

  const checks = [
    { label: "Process", state: stateOf(liveness), status: liveness.data?.status },
    { label: "Ready to serve", state: stateOf(readiness), status: readiness.data?.status },
  ];

  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">API health</h1>
      <ul className="mt-4 space-y-2">
        {checks.map((check) => (
          <li key={check.label} data-state={check.state}>
            {check.label}: {describe(check.state, check.status)}
          </li>
        ))}
      </ul>
    </main>
  );
}

function describe(state: State, status: string | undefined): string {
  switch (state) {
    case "loading":
      return "checking…";
    case "ok":
      return status ?? "";
    case "failed":
      return "not answering";
  }
}
