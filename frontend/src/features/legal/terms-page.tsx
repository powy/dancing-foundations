import { m } from "@/lib/paraglide/messages";
import { LegalPage, LegalSection } from "./legal-page";
import { publisher } from "./publisher";

export function TermsPage() {
  const contact = publisher.contact;
  const dsa = m.legal_terms_dsa();
  return (
    <LegalPage title={m.legal_terms_title()}>
      <LegalSection heading={m.legal_terms_purpose_heading()}>
        <p>{m.legal_terms_purpose({ name: publisher.name })}</p>
      </LegalSection>
      <LegalSection heading={m.legal_terms_access_heading()}>
        <p>{m.legal_terms_access()}</p>
      </LegalSection>
      <LegalSection heading={m.legal_terms_use_heading()} note={dsa}>
        <p>{m.legal_terms_use()}</p>
      </LegalSection>
      <LegalSection heading={m.legal_terms_content_heading()} note={dsa}>
        <p>{m.legal_terms_content()}</p>
      </LegalSection>
      <LegalSection heading={m.legal_terms_complaints_heading()} note={dsa}>
        <p>{m.legal_terms_complaints({ contact })}</p>
      </LegalSection>
      <LegalSection heading={m.legal_terms_liability_heading()}>
        <p>{m.legal_terms_liability()}</p>
      </LegalSection>
      <LegalSection heading={m.legal_terms_suspension_heading()}>
        <p>{m.legal_terms_suspension()}</p>
      </LegalSection>
      <LegalSection heading={m.legal_terms_changes_heading()} note={dsa}>
        <p>{m.legal_terms_changes()}</p>
      </LegalSection>
      <LegalSection heading={m.legal_terms_law_heading()}>
        <p>{m.legal_terms_law({ contact })}</p>
      </LegalSection>
    </LegalPage>
  );
}
