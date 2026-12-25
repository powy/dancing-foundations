import { sleep } from "./account.js";

/** The length of the sign-in window `contract/conformance.env` sets. */
export const WINDOW_SECONDS = 60;

/**
 * Wait for the next window when little of the current one is left.
 *
 * A window is fixed and starts on a multiple of its length (the sign-up window is longer than a
 * minute, and a multiple of it): a case that counts must not straddle the end of one, so it
 * starts only when most of the current one is left.
 */
export async function startInFreshWindow(): Promise<void> {
  const left = WINDOW_SECONDS - ((Date.now() / 1000) % WINDOW_SECONDS);
  if (left < 15) await sleep((left + 0.5) * 1000);
}

/**
 * The timeout of a case that calls `startInFreshWindow`: the wait alone may take 15 seconds of the
 * suite's 20, so the case has the time of its requests on top of it.
 */
export const COUNTING_TIMEOUT = 20_000 + 15_500;
