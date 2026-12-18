import { createFileRoute } from "@tanstack/react-router";
import { ItemDetailPage } from "@/features/items/item-detail-page";

export const Route = createFileRoute("/o/$organizationId/items/$itemId")({
  component: ItemDetailPage,
});
