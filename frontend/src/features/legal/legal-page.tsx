import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { m } from "@/lib/paraglide/messages";

type Props = { title: string; children: ReactNode };

// What the four legal pages share: the title, the warning that the text is a template, and the
// way home.
export function LegalPage({ title, children }: Props) {
  return (
    <main className="mx-auto max-w-2xl p-6">
      <h1 className="text-xl font-semibold">{title}</h1>
      <p role="note" className="mt-4 rounded border p-3">
        {m.legal_template_warning()}
      </p>
      {children}
      <p className="mt-6">
        <ParaglideMessage
          message={m.legal_back}
          markup={{ link: ({ children: text }) => <Link to="/">{text}</Link> }}
        />
      </p>
    </main>
  );
}

type SectionProps = { heading: string; note?: string; children: ReactNode };

// One titled section; `note` marks a section a rule requires (the DSA's Article 14 in the terms).
export function LegalSection({ heading, note, children }: SectionProps) {
  return (
    <section className="mt-6 space-y-2">
      <h2 className="font-semibold">{heading}</h2>
      {note !== undefined && <p className="text-sm italic">{note}</p>}
      {children}
    </section>
  );
}
