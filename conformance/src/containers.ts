// The stack's own containers, for the cases that stop or start a process (CTR-R28, ADR-0124 rule
// 10): a signal is sent to a process, and its exit read, which no request can show. The suite is
// given the engine's socket and the stack's name, and finds a container by the service name of
// its Compose file, so another stack of the same shape serves as well.
import http from "node:http";

function setting(name: string, fallback?: string): string {
  const value = process.env[name] ?? fallback;
  if (value === undefined || value === "") {
    throw new Error(`${name} is not set: run the suite with \`mise run conformance\``);
  }
  return value;
}

interface Answer {
  status: number;
  body: Buffer;
}

function engine(method: string, path: string): Promise<Answer> {
  const socketPath = setting("CONFORMANCE_ENGINE_SOCKET", "/var/run/docker.sock");
  return new Promise((resolve, reject) => {
    const request = http.request({ socketPath, method, path }, (response) => {
      const chunks: Buffer[] = [];
      response.on("data", (chunk: Buffer) => chunks.push(chunk));
      response.on("end", () =>
        resolve({ status: response.statusCode ?? 0, body: Buffer.concat(chunks) }),
      );
    });
    request.on("error", reject);
    request.end();
  });
}

async function engineJson(method: string, path: string): Promise<unknown> {
  const answer = await engine(method, path);
  if (answer.status >= 300) {
    throw new Error(`${method} ${path}: ${answer.status} ${answer.body.toString("utf8")}`);
  }
  return JSON.parse(answer.body.toString("utf8"));
}

/** The container of a service of the stack, by the labels Compose gives it. */
export async function containerOf(service: string): Promise<string> {
  const labels = [
    `com.docker.compose.project=${setting("CONFORMANCE_STACK_NAME")}`,
    `com.docker.compose.service=${service}`,
  ];
  const filters = encodeURIComponent(JSON.stringify({ label: labels }));
  const found = (await engineJson("GET", `/containers/json?all=1&filters=${filters}`)) as {
    Id: string;
  }[];
  const [first] = found;
  if (first === undefined) throw new Error(`the stack has no container for the service ${service}`);
  return first.Id;
}

export interface ContainerState {
  running: boolean;
  exitCode: number;
  /** The container's own health check, when it has one. */
  health: string | undefined;
}

export async function stateOf(id: string): Promise<ContainerState> {
  const inspected = (await engineJson("GET", `/containers/${id}/json`)) as {
    State: { Running: boolean; ExitCode: number; Health?: { Status: string } };
  };
  return {
    running: inspected.State.Running,
    exitCode: inspected.State.ExitCode,
    health: inspected.State.Health?.Status,
  };
}

/** Sends a signal to the container's first process, as `docker kill --signal` does. */
export async function sendSignal(id: string, signal: string): Promise<void> {
  const answer = await engine("POST", `/containers/${id}/kill?signal=${signal}`);
  if (answer.status !== 204) throw new Error(`kill ${signal}: ${answer.status}`);
}

/** Starts a stopped container; one already running is left as it is. */
export async function start(id: string): Promise<void> {
  const answer = await engine("POST", `/containers/${id}/start`);
  if (answer.status !== 204 && answer.status !== 304) throw new Error(`start: ${answer.status}`);
}

/** What the container's process wrote, both streams, without the engine's framing. */
export async function logsOf(id: string): Promise<string> {
  const answer = await engine("GET", `/containers/${id}/logs?stdout=1&stderr=1`);
  const parts: string[] = [];
  let offset = 0;
  // Each frame is a header of eight bytes (the stream, then the length of the frame) and its text.
  while (offset + 8 <= answer.body.length) {
    const length = answer.body.readUInt32BE(offset + 4);
    parts.push(answer.body.subarray(offset + 8, offset + 8 + length).toString("utf8"));
    offset += 8 + length;
  }
  return parts.join("");
}

/** Waits until the container is no longer running, and says how it ended. */
export async function exitOf(id: string, seconds: number): Promise<ContainerState> {
  const deadline = Date.now() + seconds * 1000;
  for (;;) {
    const state = await stateOf(id);
    if (!state.running) return state;
    if (Date.now() > deadline) throw new Error(`the container still runs after ${seconds} s`);
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}
