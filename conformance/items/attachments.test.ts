import {
  filesGet,
  filesStartUpload,
  itemsAttachFile,
  itemsCreate,
  itemsDelete,
  itemsDeleteAttachment,
  itemsListAttachments,
} from "@app/api-client";
import { describe, expect, it } from "vitest";
import { createdBy } from "../organizations/support.js";
import { proofHeaders, signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";

// The attachments of an item, the example of files (ADR-0055, ADR-0058, C03). The cases that need
// the database or the storage under the API are `CASE-FILES-012` and `CASE-FILES-013`.
const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

function png(size: number): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(size);
  bytes.set(PNG_SIGNATURE);
  return bytes;
}

async function itemOf(cookie: string, organizationId: string) {
  const { response, data } = await itemsCreate({
    path: { organization_id: organizationId },
    body: { title: "Chair" },
    headers: withSession(cookie),
  });
  if (response?.status !== 201 || data === undefined) {
    throw new Error(`creating an item answered ${response?.status}`);
  }
  return data;
}

/** A file made `ready` through the two-step upload, not yet attached. */
async function uploaded(cookie: string, organizationId: string, bytes: Uint8Array<ArrayBuffer>) {
  const started = await filesStartUpload({
    path: { organization_id: organizationId },
    body: {
      policy: "item_attachment",
      name: "picture.png",
      size_bytes: bytes.length,
      type: "image/png",
    },
    headers: withSession(cookie),
  });
  if (started.response?.status !== 201 || started.data === undefined) {
    throw new Error(`announcing a file answered ${started.response?.status}`);
  }
  const sent = await plainFetch(new URL(started.data.upload_url).pathname, {
    method: "PUT",
    headers: {
      ...proofHeaders(),
      ...withSession(cookie),
      "Content-Type": "application/octet-stream",
    },
    body: bytes,
  });
  if (sent.status !== 200) {
    throw new Error(`sending a file answered ${sent.status}`);
  }
  return started.data.file_id;
}

async function attached(cookie: string, organizationId: string, itemId: string, fileId: string) {
  return itemsAttachFile({
    path: { organization_id: organizationId, item_id: itemId },
    body: { file_id: fileId },
    headers: withSession(cookie),
  });
}

function downloadOf(cookie: string, organizationId: string, itemId: string, attachmentId: string) {
  return plainFetch(
    `/api/orgs/${organizationId}/items/${itemId}/attachments/${attachmentId}/content`,
    { headers: withSession(cookie) },
  );
}

describe("the attachments of an item", () => {
  it("CONF-FILES-007: attaches an uploaded file, lists it and serves the same bytes as an attachment", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const item = await itemOf(owner.cookie, organization.id);
    const bytes = png(1024);
    const fileId = await uploaded(owner.cookie, organization.id, bytes);

    const created = await attached(owner.cookie, organization.id, item.id, fileId);
    const listed = await itemsListAttachments({
      path: { organization_id: organization.id, item_id: item.id },
      headers: withSession(owner.cookie),
    });

    expect(created.response?.status).toBe(201);
    expect(created.response?.headers.get("cache-control")).toBe("no-store");
    expect(created.data).toMatchObject({
      file_id: fileId,
      name: "picture.png",
      size_bytes: bytes.length,
      type: "image/png",
    });
    expect(created.response?.headers.get("location")).toBe(
      `/api/orgs/${organization.id}/items/${item.id}/attachments/${created.data?.id}`,
    );
    expect(listed.data?.attachments).toEqual([created.data]);
    const served = await downloadOf(owner.cookie, organization.id, item.id, created.data?.id ?? "");
    expect(served.status).toBe(200);
    expect(new Uint8Array(await served.arrayBuffer())).toEqual(bytes);
    expect(served.headers.get("content-type")).toBe("image/png");
    expect(served.headers.get("content-disposition")).toMatch(/^attachment;/);
    expect(served.headers.get("x-content-type-options")).toBe("nosniff");
  });

  it("CONF-FILES-008: answer 401 with no session and the same 404 for a non-member, on every attachment route", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const item = await itemOf(owner.cookie, organization.id);
    const fileId = await uploaded(owner.cookie, organization.id, png(256));
    const created = await attached(owner.cookie, organization.id, item.id, fileId);
    const attachmentId = created.data?.id ?? "";
    const path = { organization_id: organization.id, item_id: item.id };
    const calls = (headers: Record<string, string>) => [
      itemsListAttachments({ path, headers }),
      itemsAttachFile({ path, body: { file_id: fileId }, headers }),
      itemsDeleteAttachment({ path: { ...path, attachment_id: attachmentId }, headers }),
    ];

    const anonymous = await Promise.all(calls(proofHeaders()));
    const foreign = await Promise.all(calls(withSession(stranger.cookie)));
    const download = await plainFetch(
      `/api/orgs/${organization.id}/items/${item.id}/attachments/${attachmentId}/content`,
      { headers: withSession(stranger.cookie) },
    );

    for (const result of anonymous) {
      expect(result.response?.status).toBe(401);
    }
    for (const result of foreign) {
      expect([result.response?.status, (result.error as { code: string }).code]).toEqual([
        404,
        "not_found",
      ]);
    }
    expect(download.status).toBe(404);
    // Nothing changed for the owner.
    const kept = await downloadOf(owner.cookie, organization.id, item.id, attachmentId);
    expect(kept.status).toBe(200);
  });

  it("CONF-FILES-009: finds an attachment only under its own item and organization", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const other = await createdBy(owner.cookie, "Globex");
    const item = await itemOf(owner.cookie, organization.id);
    const second = await itemOf(owner.cookie, organization.id);
    const foreignItem = await itemOf(owner.cookie, other.id);
    const fileId = await uploaded(owner.cookie, organization.id, png(256));
    const created = await attached(owner.cookie, organization.id, item.id, fileId);
    const attachmentId = created.data?.id ?? "";

    const underOtherItem = await downloadOf(owner.cookie, organization.id, second.id, attachmentId);
    const underOtherOrganization = await downloadOf(
      owner.cookie,
      other.id,
      foreignItem.id,
      attachmentId,
    );
    const removedElsewhere = await itemsDeleteAttachment({
      path: { organization_id: organization.id, item_id: second.id, attachment_id: attachmentId },
      headers: withSession(owner.cookie),
    });
    const toForeignItem = await attached(owner.cookie, other.id, foreignItem.id, fileId);
    const toUnknownItem = await attached(
      owner.cookie,
      organization.id,
      "00000000-0000-4000-8000-000000000000",
      fileId,
    );

    expect(underOtherItem.status).toBe(404);
    expect(underOtherOrganization.status).toBe(404);
    expect(removedElsewhere.response?.status).toBe(404);
    // A file of another organization is refused as a bad field, never attached.
    expect(toForeignItem.response?.status).toBe(422);
    expect(toUnknownItem.response?.status).toBe(404);
  });

  it("CONF-FILES-010: refuses a file that does not exist, and a file attached twice", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const item = await itemOf(owner.cookie, organization.id);
    const second = await itemOf(owner.cookie, organization.id);
    const fileId = await uploaded(owner.cookie, organization.id, png(256));
    await attached(owner.cookie, organization.id, item.id, fileId);

    const unknown = await attached(
      owner.cookie,
      organization.id,
      item.id,
      "00000000-0000-4000-8000-000000000000",
    );
    const again = await attached(owner.cookie, organization.id, item.id, fileId);
    const elsewhere = await attached(owner.cookie, organization.id, second.id, fileId);

    expect(unknown.response?.status).toBe(422);
    expect((unknown.error as { errors: { location: string[] }[] }).errors[0]?.location).toEqual([
      "body",
      "file_id",
    ]);
    expect(again.response?.status).toBe(409);
    expect(elsewhere.response?.status).toBe(409);
  });

  it("CONF-FILES-011: detaching removes the attachment and its file, and deleting the item removes its attachments", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const item = await itemOf(owner.cookie, organization.id);
    const first = await uploaded(owner.cookie, organization.id, png(256));
    const second = await uploaded(owner.cookie, organization.id, png(512));
    const one = await attached(owner.cookie, organization.id, item.id, first);
    await attached(owner.cookie, organization.id, item.id, second);
    const path = { organization_id: organization.id, item_id: item.id };
    const file = (fileId: string) =>
      filesGet({
        path: { organization_id: organization.id, file_id: fileId },
        headers: withSession(owner.cookie),
      });

    const detached = await itemsDeleteAttachment({
      path: { ...path, attachment_id: one.data?.id ?? "" },
      headers: withSession(owner.cookie),
    });
    const afterDetach = await itemsListAttachments({ path, headers: withSession(owner.cookie) });
    const detachedFile = await file(first);
    const again = await itemsDeleteAttachment({
      path: { ...path, attachment_id: one.data?.id ?? "" },
      headers: withSession(owner.cookie),
    });
    // A refused deletion leaves the attachments where they were.
    const refused = await itemsDelete({
      path,
      headers: { ...withSession(owner.cookie), "If-Match": '"99"' },
    });
    const intact = await file(second);
    const removed = await itemsDelete({
      path,
      headers: { ...withSession(owner.cookie), "If-Match": `"${item.version}"` },
    });
    const goneFile = await file(second);

    expect(detached.response?.status).toBe(204);
    expect(afterDetach.data?.attachments.map((a) => a.file_id)).toEqual([second]);
    expect(detachedFile.response?.status).toBe(404);
    expect(again.response?.status).toBe(404);
    expect(refused.response?.status).toBe(412);
    expect(intact.response?.status).toBe(200);
    expect(removed.response?.status).toBe(204);
    expect(goneFile.response?.status).toBe(404);
  });
});
