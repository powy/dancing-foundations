import { m } from "@/lib/paraglide/messages";
import { LegalPage, LegalSection } from "./legal-page";
import { publisher } from "./publisher";

export function NoticePage() {
  return (
    <LegalPage title={m.legal_notice_title()}>
      <LegalSection heading={m.legal_notice_publisher_heading()}>
        <p>{m.legal_notice_publisher_name({ name: publisher.name, form: publisher.legalForm })}</p>
        <p>{m.legal_notice_capital({ value: publisher.shareCapital })}</p>
        <p>{m.legal_notice_address({ value: publisher.address })}</p>
        <p>{m.legal_notice_registration({ value: publisher.registration })}</p>
        <p>{m.legal_notice_vat({ value: publisher.vatNumber })}</p>
        <p>{m.legal_notice_contact({ value: publisher.contact })}</p>
      </LegalSection>
      <LegalSection heading={m.legal_notice_director_heading()}>
        <p>{m.legal_notice_director({ name: publisher.director })}</p>
      </LegalSection>
      <LegalSection heading={m.legal_notice_host_heading()}>
        <p>
          {m.legal_notice_host({
            name: publisher.hostName,
            address: publisher.hostAddress,
            phone: publisher.hostPhone,
          })}
        </p>
      </LegalSection>
    </LegalPage>
  );
}
