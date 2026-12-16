import { createFileRoute } from "@tanstack/react-router";
import { CompleteSignUpPage } from "@/features/accounts/complete-sign-up-page";

export const Route = createFileRoute("/signup/complete")({ component: CompleteSignUpPage });
