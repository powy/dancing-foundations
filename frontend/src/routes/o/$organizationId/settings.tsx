import { createFileRoute } from "@tanstack/react-router";
import { OrganizationSettingsPage } from "@/features/organizations/organization-settings-page";

export const Route = createFileRoute("/o/$organizationId/settings")({
  component: OrganizationSettingsPage,
});
