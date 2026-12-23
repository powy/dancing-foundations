import type { QueryClient } from "@tanstack/react-query";
import { createRootRouteWithContext, Outlet } from "@tanstack/react-router";
import { SiteFooter } from "@/components/site-footer";
import { ConsentBanner } from "@/features/legal/consent-banner";

export type RouterContext = { queryClient: QueryClient };

function Root() {
  return (
    <>
      <Outlet />
      <SiteFooter />
      <ConsentBanner />
    </>
  );
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: Root,
});
