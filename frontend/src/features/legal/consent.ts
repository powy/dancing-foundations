// The visitor's choice about cookies that are not strictly necessary (C07). The choice is
// remembered for a limited time, then asked again; it is kept in the browser's storage, which no
// request carries, and is never written before the visitor chooses.
const STORAGE_KEY = "consent";
export const CONSENT_LIFETIME_MS = 6 * 30 * 24 * 60 * 60 * 1000;

export type Choice = "accepted" | "refused";

type Stored = { choice: Choice; at: number };

// The banner and every optional cookie or tracker stay off until a project adds one and turns
// this on. Analytics configured as the CNIL requires may run without consent: decided per project.
export const NON_ESSENTIAL_COOKIES = false;

export function readChoice(storage: Pick<Storage, "getItem">, now: number): Choice | null {
  const stored = parse(storage.getItem(STORAGE_KEY));
  return stored !== null && stored.at <= now && now - stored.at < CONSENT_LIFETIME_MS
    ? stored.choice
    : null;
}

export function saveChoice(storage: Pick<Storage, "setItem">, choice: Choice, now: number): void {
  const stored: Stored = { choice, at: now };
  storage.setItem(STORAGE_KEY, JSON.stringify(stored));
}

// The gate every optional cookie or tracker goes through: only an unexpired "accepted" opens it.
export function mayUseOptionalCookies(
  storage: Pick<Storage, "getItem">,
  now: number,
  enabled: boolean = NON_ESSENTIAL_COOKIES,
): boolean {
  return enabled && readChoice(storage, now) === "accepted";
}

function parse(raw: string | null): Stored | null {
  if (raw === null) {
    return null;
  }
  try {
    const value: unknown = JSON.parse(raw);
    if (typeof value === "object" && value !== null && "choice" in value && "at" in value) {
      const { choice, at } = value;
      if ((choice === "accepted" || choice === "refused") && typeof at === "number") {
        return { choice, at };
      }
    }
  } catch {
    return null;
  }
  return null;
}
