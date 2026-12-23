import { filesCompleteUpload, filesGet, filesStartUpload } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { createdBy } from "../organizations/support.js";
import { proofHeaders, signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";

// The two-step upload and the download (ADR-0055, ADR-0058). The direct mode, the race of two
// requests and the cases that need the storage itself are `CASE-FILES-001` to `CASE-FILES-007`.
const nobody = "00000000-0000-4000-8000-000000000000";
const MEBIBYTE = 1024 * 1024;
const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

function png(size: number): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(size);
  bytes.set(PNG_SIGNATURE);
  return bytes;
}

async function announce(cookie: string, organizationId: string, size: number, type = "image/png") {
  return filesStartUpload({
    path: { organization_id: organizationId },
    body: { policy: "item_attachment", name: "picture.png", size_bytes: size, type },
    headers: withSession(cookie),
  });
}

/** Sends bytes to the address a started upload gave: only its path, the stack's address is ours. */
async function send(cookie: string, uploadUrl: string, bytes: Uint8Array<ArrayBuffer>) {
  return plainFetch(new URL(uploadUrl).pathname, {
    method: "PUT",
    headers: {
      ...proofHeaders(),
      ...withSession(cookie),
      "Content-Type": "application/octet-stream",
    },
    body: bytes,
  });
}

async function uploaded(cookie: string, organizationId: string, bytes: Uint8Array<ArrayBuffer>) {
  const started = await announce(cookie, organizationId, bytes.length);
  if (started.response?.status !== 201 || started.data === undefined) {
    throw new Error(`announcing a file answered ${started.response?.status}`);
  }
  const sent = await send(cookie, started.data.upload_url, bytes);
  return { started: started.data, sent };
}

function download(cookie: string, organizationId: string, fileId: string) {
  return plainFetch(`/api/orgs/${organizationId}/files/${fileId}/content`, {
    headers: withSession(cookie),
  });
}

describe("the upload of a file", () => {
  it("CONF-FILES-001: announces, receives, completes, describes and serves a file as an attachment", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const bytes = png(2048);

    const started = await announce(owner.cookie, organization.id, bytes.length);

    expect(started.response?.status).toBe(201);
    expect(started.response?.headers.get("cache-control")).toBe("private, no-store");
    expect(started.data?.method).toBe("PUT");
    const sent = await send(owner.cookie, started.data?.upload_url ?? "", bytes);
    expect(sent.status).toBe(200);
    const file = await sent.json();
    expect(file).toMatchObject({
      id: started.data?.file_id,
      name: "picture.png",
      size_bytes: bytes.length,
      type: "image/png",
    });
    const completed = await filesCompleteUpload({
      path: { organization_id: organization.id, file_id: file.id },
      headers: withSession(owner.cookie),
    });
    const described = await filesGet({
      path: { organization_id: organization.id, file_id: file.id },
      headers: withSession(owner.cookie),
    });
    expect(completed.data).toEqual(file);
    expect(described.data).toEqual(file);

    const served = await download(owner.cookie, organization.id, file.id);

    expect(served.status).toBe(200);
    expect(new Uint8Array(await served.arrayBuffer())).toEqual(bytes);
    expect(served.headers.get("content-type")).toBe("image/png");
    expect(served.headers.get("content-disposition")).toMatch(/^attachment;/);
    expect(served.headers.get("x-content-type-options")).toBe("nosniff");
  });

  it("CONF-FILES-002: refuses an announcement over the size, of another type or of an unknown use, and creates nothing", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");

    const tooLarge = await announce(owner.cookie, organization.id, 26 * MEBIBYTE);
    const wrongType = await announce(owner.cookie, organization.id, 10, "application/x-msdownload");
    const unknown = await plainFetch(`/api/orgs/${organization.id}/files`, {
      method: "POST",
      headers: {
        ...proofHeaders(),
        ...withSession(owner.cookie),
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        policy: "no_such_use",
        name: "a.png",
        size_bytes: 1,
        type: "image/png",
      }),
    });

    expect(tooLarge.response?.status).toBe(413);
    expect(tooLarge.error).toMatchObject({ code: "payload_too_large" });
    expect(wrongType.response?.status).toBe(415);
    expect(wrongType.error).toMatchObject({ code: "unsupported_media_type" });
    expect(unknown.status).toBe(422);
    const problem = await unknown.json();
    expect(problem.code).toBe("validation_failed");
    expect(problem.errors).toMatchObject([{ location: ["body", "policy"] }]);
  });

  it("CONF-FILES-003: cuts a body longer than the use allows, whatever size was announced", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const started = await announce(owner.cookie, organization.id, 10);

    const sent = await send(owner.cookie, started.data?.upload_url ?? "", png(26 * MEBIBYTE));

    expect(sent.status).toBe(413);
    expect((await sent.json()).code).toBe("payload_too_large");
    const described = await filesGet({
      path: { organization_id: organization.id, file_id: started.data?.file_id ?? "" },
      headers: withSession(owner.cookie),
    });
    expect(described.response?.status).toBe(404);
  });

  it("CONF-FILES-004: refuses a body whose first bytes are of a type the use does not allow", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const program = new Uint8Array(256);
    program.set([0x4d, 0x5a, 0x90, 0x00]);

    // Announced as a PNG: the bytes decide.
    const { started, sent } = await uploaded(owner.cookie, organization.id, program);

    expect(sent.status).toBe(415);
    expect((await sent.json()).code).toBe("unsupported_media_type");
    const described = await filesGet({
      path: { organization_id: organization.id, file_id: started.file_id },
      headers: withSession(owner.cookie),
    });
    expect(described.response?.status).toBe(404);
  });

  it("CONF-FILES-005: changes nothing served when bytes are sent again to the address of a ready file", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const original = png(512);
    const { started } = await uploaded(owner.cookie, organization.id, original);
    const before = await filesGet({
      path: { organization_id: organization.id, file_id: started.file_id },
      headers: withSession(owner.cookie),
    });

    const again = await send(owner.cookie, started.upload_url, png(1024));

    expect(again.status).toBe(409);
    expect((await again.json()).code).toBe("conflict");
    const after = await filesGet({
      path: { organization_id: organization.id, file_id: started.file_id },
      headers: withSession(owner.cookie),
    });
    expect(after.data).toEqual(before.data);
    const served = await download(owner.cookie, organization.id, started.file_id);
    expect(new Uint8Array(await served.arrayBuffer())).toEqual(original);
  });

  it("CONF-FILES-006: does not find a file that is not ready, or one of an organization the caller is not in", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const stranger = await signUpAccount();
    const pending = await announce(owner.cookie, organization.id, 10);
    const { started } = await uploaded(owner.cookie, organization.id, png(64));

    const notReady = await download(owner.cookie, organization.id, pending.data?.file_id ?? "");
    const foreign = await download(stranger.cookie, organization.id, started.file_id);
    const unknown = await download(owner.cookie, organization.id, nobody);

    for (const response of [notReady, foreign, unknown]) {
      expect(response.status).toBe(404);
      expect((await response.json()).code).toBe("not_found");
    }
  });
});
