import { useState } from "react";
import { m } from "@/lib/paraglide/messages";
import { type Choice, NON_ESSENTIAL_COOKIES, readChoice, saveChoice } from "./consent";

type Props = { enabled?: boolean };

// Asks for consent before any cookie that is not strictly necessary. Disabled by default: it
// shows nothing and touches no storage until a project introduces such a cookie. Refusing is as
// easy as accepting: two buttons of the same weight.
export function ConsentBanner({ enabled = NON_ESSENTIAL_COOKIES }: Props) {
  const [asked, setAsked] = useState(() => enabled && !hasChoice());
  if (!asked) {
    return null;
  }
  const choose = (choice: Choice) => () => {
    keepChoice(choice);
    setAsked(false);
  };
  return (
    <section
      aria-labelledby="consent-title"
      className="fixed inset-x-0 bottom-0 border-t bg-background p-4"
    >
      <h2 id="consent-title" className="font-semibold">
        {m.consent_title()}
      </h2>
      <p className="mt-1">{m.consent_text()}</p>
      <div className="mt-2 flex gap-2">
        <button type="button" className="rounded border px-3 py-1" onClick={choose("refused")}>
          {m.consent_refuse()}
        </button>
        <button type="button" className="rounded border px-3 py-1" onClick={choose("accepted")}>
          {m.consent_accept()}
        </button>
      </div>
    </section>
  );
}

// Storage can be blocked by the browser: the visitor is then asked each time.
function hasChoice(): boolean {
  try {
    return readChoice(window.localStorage, Date.now()) !== null;
  } catch {
    return false;
  }
}

// When storage is blocked or full, the choice is not kept: the banner still closes, the gate stays
// closed (nothing reads an acceptance), and the visitor is asked again on the next visit.
function keepChoice(choice: Choice): void {
  try {
    saveChoice(window.localStorage, choice, Date.now());
  } catch {
    // Nothing to do: see above.
  }
}
