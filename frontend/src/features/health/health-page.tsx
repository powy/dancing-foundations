import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { healthLivenessOptions, healthReadinessOptions, zReadiness } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";

// What a check answered: the API's own code, or nothing when it did not answer; `undefined`
// while the request is pending.
type Answer = string | null | undefined;

export function HealthPage() {
  const liveness = useQuery(healthLivenessOptions());
  const readiness = useQuery(healthReadinessOptions());

  const alive: Answer = liveness.isPending ? undefined : (liveness.data?.status ?? null);
  const ready = readinessAnswer(readiness);
  const failing = [
    [alive, "ok"],
    [ready, "ready"],
  ].filter(([answer, expected]) => answer !== undefined && answer !== expected).length;

  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.health_title()}</h1>
      <ul className="mt-4 space-y-2">
        <li>{m.health_process({ status: shown(alive) })}</li>
        <li>{m.health_readiness({ status: shown(ready) })}</li>
      </ul>
      {failing > 0 && <p className="mt-4">{m.health_failing({ count: failing })}</p>}
      <p className="mt-4">
        <ParaglideMessage
          message={m.health_back}
          markup={{ link: ({ children }) => <Link to="/">{children}</Link> }}
        />
      </p>
    </main>
  );
}

function shown(answer: Answer): string {
  if (answer === undefined) {
    return m.health_checking();
  }
  return answer ?? m.health_not_answering();
}

// A 503 from `/readyz` carries a body that says why; any other failure is "not answering".
function readinessAnswer(query: {
  isPending: boolean;
  isError: boolean;
  error: unknown;
  data: unknown;
}): Answer {
  if (query.isPending) {
    return undefined;
  }
  const answered = zReadiness.safeParse(query.isError ? query.error : query.data);
  return answered.success ? answered.data.status : null;
}
