import { m } from "@/lib/paraglide/messages";
import { LegalPage, LegalSection } from "./legal-page";
import { publisher } from "./publisher";

export function PrivacyPage() {
  return (
    <LegalPage title={m.legal_privacy_title()}>
      <LegalSection heading={m.legal_privacy_controller_heading()}>
        <p>{m.legal_privacy_controller({ name: publisher.name, contact: publisher.contact })}</p>
      </LegalSection>
      <LegalSection heading={m.legal_privacy_purposes_heading()}>
        <ul className="list-disc pl-5">
          <li>{m.legal_privacy_purpose_account()}</li>
          <li>{m.legal_privacy_purpose_security()}</li>
          <li>{m.legal_privacy_purpose_newsletter()}</li>
        </ul>
      </LegalSection>
      <LegalSection heading={m.legal_privacy_data_heading()}>
        <p>{m.legal_privacy_data({ host: publisher.hostName })}</p>
      </LegalSection>
      <LegalSection heading={m.legal_privacy_retention_heading()}>
        <ul className="list-disc pl-5">
          <li>{m.legal_privacy_retention_inactive()}</li>
          <li>{m.legal_privacy_retention_deleted()}</li>
        </ul>
      </LegalSection>
      <LegalSection heading={m.legal_privacy_rights_heading()}>
        <p>{m.legal_privacy_rights({ contact: publisher.contact })}</p>
        <p>{m.legal_privacy_complaint()}</p>
      </LegalSection>
    </LegalPage>
  );
}
