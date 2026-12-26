import { createFileRoute } from "@tanstack/react-router";
import { OrganizationMainPage } from "@/features/organizations/main-page";

export const Route = createFileRoute("/o/$organizationId/")({ component: OrganizationMainPage });
