import { createFileRoute } from "@tanstack/react-router";
import { SettingsPage } from "@/features/accounts/settings-page";

export const Route = createFileRoute("/account/settings")({ component: SettingsPage });
