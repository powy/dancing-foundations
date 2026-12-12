import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Button } from "@/components/ui/button";
import { createQueryClient } from "./query-client";
import { createAppRouter } from "./router";

describe("the application", () => {
  it("renders the home page inside the router and the query client", async () => {
    // A client of its own for each test, so no state leaks between tests (ADR-0033).
    const queryClient = createQueryClient();
    const router = createAppRouter(queryClient, createMemoryHistory({ initialEntries: ["/"] }));

    render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("main")).toBeInTheDocument();
  });

  it("renders a shared component with the text it is given", () => {
    const label = "Save";

    render(<Button variant="outline">{label}</Button>);

    expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
  });
});
