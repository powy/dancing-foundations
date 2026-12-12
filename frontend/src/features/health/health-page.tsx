import { useQuery } from "@tanstack/react-query";
import { getLivenessOptions, getReadinessOptions, zReadiness } from "@/lib/api";

type Line = { label: string; text: string };

// Visible text is written directly until the translation catalog arrives (ADR-0076).
export function HealthPage() {
  const liveness = useQuery(getLivenessOptions());
  const readiness = useQuery(getReadinessOptions());

  const lines: Line[] = [
    { label: "Process", text: liveness.isPending ? CHECKING : (liveness.data?.status ?? FAILED) },
    { label: "Ready to serve", text: readinessText(readiness) },
  ];

  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">API health</h1>
      <ul className="mt-4 space-y-2">
        {lines.map((line) => (
          <li key={line.label}>
            {line.label}: {line.text}
          </li>
        ))}
      </ul>
    </main>
  );
}

const CHECKING = "checking…";
const FAILED = "not answering";

// A 503 from `/readyz` carries a body that says why; any other failure is "not answering".
function readinessText(query: {
  isPending: boolean;
  isError: boolean;
  error: unknown;
  data: unknown;
}): string {
  if (query.isPending) {
    return CHECKING;
  }
  const answered = zReadiness.safeParse(query.isError ? query.error : query.data);
  return answered.success ? answered.data.status : FAILED;
}
