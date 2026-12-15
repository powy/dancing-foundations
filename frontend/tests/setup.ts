import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// jsdom has no scrolling; the router calls it when a page loads.
window.scrollTo = vi.fn();

afterEach(cleanup);
