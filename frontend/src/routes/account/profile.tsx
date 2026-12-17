import { createFileRoute } from "@tanstack/react-router";
import { ProfilePage } from "@/features/accounts/profile-page";

export const Route = createFileRoute("/account/profile")({ component: ProfilePage });
