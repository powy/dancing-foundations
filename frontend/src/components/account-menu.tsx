import { Link } from "@tanstack/react-router";
import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { m } from "@/lib/paraglide/messages";

// The account icon in the corner of the page (C01), which shows and hides the account's links.
export function AccountMenu() {
  const [open, setOpen] = useState(false);
  const linksId = useId();
  return (
    <div className="absolute top-4 right-4 flex flex-col items-end gap-2">
      <Button
        type="button"
        variant="outline"
        aria-label={m.account_menu_label()}
        aria-expanded={open}
        aria-controls={linksId}
        onClick={() => setOpen(!open)}
      >
        <svg
          aria-hidden="true"
          viewBox="0 0 24 24"
          className="size-5"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
        >
          <circle cx="12" cy="8" r="4" />
          <path d="M4 21a8 8 0 0 1 16 0" />
        </svg>
      </Button>
      <ul
        id={linksId}
        hidden={!open}
        className="space-y-2 rounded-md border border-neutral-300 bg-white p-4 text-sm"
      >
        <li>
          <Link to="/account/profile">{m.profile_title()}</Link>
        </li>
        <li>
          <Link to="/account/settings">{m.settings_title()}</Link>
        </li>
        <li>
          <Link to="/sign-out">{m.signout_title()}</Link>
        </li>
      </ul>
    </div>
  );
}
