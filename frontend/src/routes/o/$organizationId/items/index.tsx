import { createFileRoute } from "@tanstack/react-router";
import { ItemsListPage } from "@/features/items/items-list-page";

export const Route = createFileRoute("/o/$organizationId/items/")({ component: ItemsListPage });
