// The rate-limit windows of ADR-0085, for the cases that count attempts against a limit.
import { sleep } from "./account.js";

export const WINDOW_SECONDS = 60;

// A window is fixed and starts on a multiple of its length (the sign-up window is longer than a
// minute, and a multiple of it): a case that counts must not straddle the end of one, so it starts
// only when most of the current one is left.
export async function startInFreshWindow(seconds = WINDOW_SECONDS): Promise<void> {
  const left = seconds - ((Date.now() / 1000) % seconds);
  if (left < 15) await sleep((left + 0.5) * 1000);
}

// The wait for a fresh window alone may take 15 seconds of the suite's 20: a case that waits has
// the time of its requests on top of it.
export const COUNTING_TIMEOUT = 20_000 + 15_500;
