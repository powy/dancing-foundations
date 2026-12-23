import { createFileRoute } from "@tanstack/react-router";
import { InvitationPage } from "@/features/organizations/invitation-page";

export const Route = createFileRoute("/invite")({ component: InvitationPage });
