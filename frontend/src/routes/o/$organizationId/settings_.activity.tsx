import { createFileRoute } from "@tanstack/react-router";
import { ActivityPage } from "@/features/organizations/activity-page";

export const Route = createFileRoute("/o/$organizationId/settings_/activity")({
  component: ActivityPage,
});
