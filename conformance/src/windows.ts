// The windows of the rate limits (ADR-0085, rule 2): fixed, and cut from the clock.
import { sleep } from "./account.js";

// The shortest window of `contract/conformance.env`; the others are multiples of it, so the end of
// any window is the end of one of these.
const SHORTEST_WINDOW_SECONDS = 60;

/** The time limit of a hook that calls `startInFreshWindow`, which waits 15.5 seconds at most. */
export const FRESH_WINDOW_TIMEOUT = 20_000;

/** Wait until at least 15 seconds of the current window are left, so a case that counts does not straddle its end. */
export async function startInFreshWindow(): Promise<void> {
  const left = SHORTEST_WINDOW_SECONDS - ((Date.now() / 1000) % SHORTEST_WINDOW_SECONDS);
  if (left < 15) await sleep((left + 0.5) * 1000);
}
