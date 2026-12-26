import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { client } from "@/lib/api";
import { server } from "../../../tests/server";
import { AttachmentsSection } from "./attachments-section";

const ORGANIZATION = "0190d3a0-0000-7000-8000-0000000000aa";
const ITEM = "0190d3a0-0000-7000-8000-0000000000bb";
const FILE = "0190d3a0-0000-7000-8000-0000000000dd";
const ATTACHMENT = "0190d3a0-0000-7000-8000-0000000000ee";
const ITEM_PATH = `*/api/orgs/${ORGANIZATION}/items/${ITEM}/attachments`;

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
});

const attachment = {
  id: ATTACHMENT,
  file_id: FILE,
  name: "plan.pdf",
  size_bytes: 2048,
  type: "application/pdf",
  created_at: "2026-12-01T10:00:00.000000Z",
};

const uploadedFile = {
  id: FILE,
  name: "plan.pdf",
  size_bytes: 5,
  type: "application/pdf",
  created_at: attachment.created_at,
};

function renderSection() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <AttachmentsSection organizationId={ORGANIZATION} itemId={ITEM} />
    </QueryClientProvider>,
  );
}

const problem = (status: number, code: string) =>
  HttpResponse.json({ status, code, errors: [], params: {}, request_id: null }, { status });

describe("the attachments of an item", () => {
  it("lists the attachments by name, size and a button to download each", async () => {
    server.use(
      http.get(ITEM_PATH, () =>
        HttpResponse.json({ attachments: [attachment], next_cursor: null }),
      ),
    );
    renderSection();

    expect(await screen.findByText("plan.pdf")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download plan.pdf" })).toBeInTheDocument();
  });

  it("announces the file, sends its bytes, attaches it and shows the new list", async () => {
    const calls: string[] = [];
    let listed = false;
    server.use(
      http.get(ITEM_PATH, () => {
        const attachments = listed ? [attachment] : [];
        return HttpResponse.json({ attachments, next_cursor: null });
      }),
      http.post(`*/api/orgs/${ORGANIZATION}/files`, async ({ request }) => {
        const body = (await request.json()) as { policy: string; name: string; size_bytes: number };
        calls.push(`start ${body.policy} ${body.name} ${body.size_bytes}`);
        return HttpResponse.json(
          {
            file_id: FILE,
            upload_url: `http://localhost/api/orgs/${ORGANIZATION}/files/${FILE}/content`,
            method: "PUT",
            headers: { "Content-Type": "application/octet-stream" },
          },
          { status: 201 },
        );
      }),
      http.put(`*/api/orgs/${ORGANIZATION}/files/${FILE}/content`, async ({ request }) => {
        calls.push(`send ${(await request.arrayBuffer()).byteLength}`);
        return HttpResponse.json(uploadedFile);
      }),
      http.post(`*/api/orgs/${ORGANIZATION}/files/${FILE}/complete`, () => {
        calls.push("complete");
        return HttpResponse.json(uploadedFile);
      }),
      http.post(ITEM_PATH, async ({ request }) => {
        calls.push(`attach ${((await request.json()) as { file_id: string }).file_id}`);
        listed = true;
        return HttpResponse.json(attachment, { status: 201 });
      }),
    );
    renderSection();
    const user = userEvent.setup();

    await user.upload(
      await screen.findByLabelText("Attach a file"),
      new File(["%PDF-"], "plan.pdf", { type: "application/pdf" }),
    );

    expect(await screen.findByText("plan.pdf")).toBeInTheDocument();
    expect(calls).toEqual([
      "start item_attachment plan.pdf 5",
      "send 5",
      "complete",
      `attach ${FILE}`,
    ]);
  });

  it("tells a file that is too large, and one of a type that is not allowed", async () => {
    let status = 413;
    server.use(
      http.get(ITEM_PATH, () => HttpResponse.json({ attachments: [], next_cursor: null })),
      http.post(`*/api/orgs/${ORGANIZATION}/files`, () =>
        status === 413 ? problem(413, "payload_too_large") : problem(415, "unsupported_media_type"),
      ),
    );
    renderSection();
    const user = userEvent.setup();
    const input = await screen.findByLabelText("Attach a file");

    await user.upload(input, new File(["x"], "a.bin"));
    expect(await screen.findByRole("alert")).toHaveTextContent("too large");

    status = 415;
    await user.upload(input, new File(["y"], "b.bin"));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("cannot be attached"));
  });

  it("tells an item that already carries as many files as the API allows", async () => {
    server.use(
      http.get(ITEM_PATH, () => HttpResponse.json({ attachments: [], next_cursor: null })),
      http.post(`*/api/orgs/${ORGANIZATION}/files`, () =>
        HttpResponse.json(
          {
            file_id: FILE,
            upload_url: `http://localhost/api/orgs/${ORGANIZATION}/files/${FILE}/content`,
            method: "PUT",
            headers: { "Content-Type": "application/octet-stream" },
          },
          { status: 201 },
        ),
      ),
      http.put(`*/api/orgs/${ORGANIZATION}/files/${FILE}/content`, () =>
        HttpResponse.json(uploadedFile),
      ),
      http.post(`*/api/orgs/${ORGANIZATION}/files/${FILE}/complete`, () =>
        HttpResponse.json(uploadedFile),
      ),
      http.post(ITEM_PATH, () => problem(409, "attachment_limit_reached")),
    );
    renderSection();
    const user = userEvent.setup();

    await user.upload(
      await screen.findByLabelText("Attach a file"),
      new File(["%PDF-"], "plan.pdf", { type: "application/pdf" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("as many files as it can hold");
  });

  it.each(["announce", "send", "complete"])(
    "tells that the organization's storage is full, refused at the step: %s",
    async (refusedStep) => {
      const full = () => problem(409, "storage_quota_reached");
      const filePath = `/api/orgs/${ORGANIZATION}/files/${FILE}`;
      server.use(
        http.get(ITEM_PATH, () => HttpResponse.json({ attachments: [], next_cursor: null })),
        http.post(`*/api/orgs/${ORGANIZATION}/files`, () =>
          refusedStep === "announce"
            ? full()
            : HttpResponse.json(
                {
                  file_id: FILE,
                  // The page's own origin, as the API gives it: the bytes go through the client.
                  upload_url: `${window.location.origin}${filePath}/content`,
                  method: "PUT",
                  headers: { "Content-Type": "application/octet-stream" },
                },
                { status: 201 },
              ),
        ),
        http.put(`*${filePath}/content`, () =>
          refusedStep === "send" ? full() : HttpResponse.json(uploadedFile),
        ),
        http.post(`*${filePath}/complete`, () =>
          refusedStep === "complete" ? full() : HttpResponse.json(uploadedFile),
        ),
      );
      renderSection();

      await userEvent
        .setup()
        .upload(await screen.findByLabelText("Attach a file"), new File(["x"], "a.txt"));

      expect(await screen.findByRole("alert")).toHaveTextContent("no room left for this file");
    },
  );

  it("tells a conflict that is not the quota as a failure", async () => {
    server.use(
      http.get(ITEM_PATH, () => HttpResponse.json({ attachments: [], next_cursor: null })),
      http.post(`*/api/orgs/${ORGANIZATION}/files`, () => problem(409, "conflict")),
    );
    renderSection();

    await userEvent
      .setup()
      .upload(await screen.findByLabelText("Attach a file"), new File(["x"], "a.txt"));

    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong");
  });

  it("removes an attachment and shows the list again", async () => {
    let removed = false;
    server.use(
      http.get(ITEM_PATH, () =>
        HttpResponse.json({ attachments: removed ? [] : [attachment], next_cursor: null }),
      ),
      http.delete(`${ITEM_PATH}/${ATTACHMENT}`, () => {
        removed = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderSection();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Remove plan.pdf" }));

    expect(await screen.findByText("This item has no attachments.")).toBeInTheDocument();
  });
});
