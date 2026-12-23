import { createFileRoute } from "@tanstack/react-router";
import { ProviderSignUpPage } from "@/features/accounts/provider-sign-up-page";

export const Route = createFileRoute("/signup/provider")({ component: ProviderSignUpPage });
