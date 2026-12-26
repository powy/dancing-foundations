// The windows of the rate limits (ADR-0085, rule 2): fixed, and cut from the clock.
import { sleep } from "./account.js";

// The shortest window of `contract/conformance.env`; the others are multiples of it, so the end of
// any window is the end of one of these.
const SHORTEST_WINDOW_SECONDS = 60;

/** The time limit of a hook that calls `startInFreshWindow`, which waits 15.5 seconds at most. */
export const FRESH_WINDOW_TIMEOUT = 20_000;

/**
 * Wait until at least 15 seconds of the current window are left, so a case that counts does not
 * straddle its end. A hook calls it in a function of its own: it would get the test's context as
 * the length of the window.
 */
export async function startInFreshWindow(seconds = SHORTEST_WINDOW_SECONDS): Promise<void> {
  const left = seconds - ((Date.now() / 1000) % seconds);
  if (left < 15) await sleep((left + 0.5) * 1000);
}
