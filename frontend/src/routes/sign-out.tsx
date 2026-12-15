import { createFileRoute } from "@tanstack/react-router";
import { SignOutPage } from "@/features/accounts/sign-out-page";

export const Route = createFileRoute("/sign-out")({ component: SignOutPage });
