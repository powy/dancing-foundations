import { createFileRoute } from "@tanstack/react-router";
import { SignInMethodsPage } from "@/features/accounts/sign-in-methods-page";

export const Route = createFileRoute("/account/sign-in-methods")({ component: SignInMethodsPage });
