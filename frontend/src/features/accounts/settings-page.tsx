import { AccountPageFrame } from "@/components/account-page-frame";
import { m } from "@/lib/paraglide/messages";

export function SettingsPage() {
  return <AccountPageFrame title={m.settings_title()}>{() => null}</AccountPageFrame>;
}
