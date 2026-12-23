import { createFileRoute } from "@tanstack/react-router";
import { NoticePage } from "@/features/legal/notice-page";

export const Route = createFileRoute("/legal/notice")({ component: NoticePage });
