import { createFileRoute } from "@tanstack/react-router";
import { NewItemPage } from "@/features/items/new-item-page";

export const Route = createFileRoute("/o/$organizationId/items/new")({ component: NewItemPage });
