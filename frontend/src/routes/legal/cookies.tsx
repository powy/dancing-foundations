import { createFileRoute } from "@tanstack/react-router";
import { CookiesPage } from "@/features/legal/cookies-page";

export const Route = createFileRoute("/legal/cookies")({ component: CookiesPage });
