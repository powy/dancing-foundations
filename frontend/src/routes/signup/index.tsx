import { createFileRoute } from "@tanstack/react-router";
import { SignUpPage } from "@/features/accounts/sign-up-page";

export const Route = createFileRoute("/signup/")({ component: SignUpPage });
