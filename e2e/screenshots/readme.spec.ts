import { expect, type Page, test } from "@playwright/test";
import { linkInMail, signIn, signOut, signUp } from "../tests/support/account";

// The stack is new at each run, so fixed addresses are free.
const OWNER = "ada@example.com";
const MEMBER = "grace@example.com";
const INVITED = "alan@example.com";

// The instant every date of the pages shows.
const SHOWN_INSTANT = Date.UTC(2026, 0, 15, 10, 0);

// The one thing of the pages that changes from a run to the next is the dates. With a fixed one,
// the same pages give the same files, so `git status` after a run says whether a page changed.
async function showOneDate(page: Page): Promise<void> {
  await page.addInitScript((instant) => {
    const { prototype } = Intl.DateTimeFormat;
    const read = Object.getOwnPropertyDescriptor(prototype, "format")?.get;
    Object.defineProperty(prototype, "format", {
      get(this: Intl.DateTimeFormat) {
        const format = read?.call(this) as Intl.DateTimeFormat["format"];
        return () => format(instant);
      },
    });
  }, SHOWN_INSTANT);
}

// A text only the right page shows, once its data is read.
const SHOWN_TEXT = {
  members: INVITED,
  activity: "You created the organization.",
  item: "measurements.txt",
  items: "Meeting room chairs",
};

async function takePicture(page: Page, name: keyof typeof SHOWN_TEXT): Promise<void> {
  // A page just opened has no focused field and no message of the action before.
  await page.reload({ waitUntil: "networkidle" });
  // Never the picture of a page still loading, that failed, or that asks to sign in.
  await expect(page.getByText(SHOWN_TEXT[name])).toBeVisible();
  await expect(page.getByText("Loading…")).toHaveCount(0);
  await expect(page.getByRole("alert").or(page.getByRole("status"))).toHaveCount(0);
  await page.screenshot({ path: `../docs/screenshots/${name}.png`, fullPage: true });
}

async function createItem(page: Page, itemsUrl: string, title: string, description: string) {
  await page.goto(`${itemsUrl}/new`);
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Description").fill(description);
  await page.getByRole("button", { name: "Create the item" }).click();
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]{36}$/);
}

async function invite(page: Page, address: string): Promise<void> {
  await page.getByLabel("Email address").fill(address);
  await page.getByRole("button", { name: "Send the invitation" }).click();
  await expect(page.getByText(address, { exact: true })).toBeVisible();
}

test("take the pictures of the README", async ({ page, request }) => {
  test.setTimeout(120_000);
  await showOneDate(page);

  // An organization with two members and an invitation, all made through the pages.
  await signUp(page, request, MEMBER);
  await signOut(page);
  await signUp(page, request, OWNER);
  await page.goto("/o/new");
  await page.getByLabel("Organization name").fill("Acme");
  await page.getByRole("button", { name: "Create the organization" }).click();
  await expect(page).toHaveURL(/\/o\/[0-9a-f-]{36}\/settings$/);
  const settingsUrl = page.url();
  const itemsUrl = settingsUrl.replace(/settings$/, "items");

  await page.goto(`${settingsUrl}/members`);
  await invite(page, MEMBER);
  await signOut(page);
  await signIn(page, MEMBER);
  await page.goto(await linkInMail(request, MEMBER, "invite"));
  await page.getByRole("button", { name: "Accept the invitation" }).click();
  await expect(page.getByText("Your role: member")).toBeVisible();
  await signOut(page);
  await signIn(page, OWNER);

  await page.goto(`${settingsUrl}/members`);
  await page.getByLabel(`Role of ${MEMBER}`).selectOption("admin");
  await expect(page.getByText(/Role: administrator/)).toBeVisible();
  await invite(page, INVITED);
  await takePicture(page, "members");

  await page.goto(`${settingsUrl}/activity`);
  await takePicture(page, "activity");

  await createItem(page, itemsUrl, "Meeting room chairs", "Twelve, in oak.");
  await createItem(page, itemsUrl, "Whiteboard", "For the room on the second floor.");
  await createItem(page, itemsUrl, "Standing desk", "Height from 70 to 120 cm.");
  await page.getByLabel("Attach a file").setInputFiles({
    name: "measurements.txt",
    mimeType: "text/plain",
    // Long enough for the page to show a size other than 0 kB.
    buffer: Buffer.from("Width: 160 cm\n".repeat(1500)),
  });
  await expect(page.getByText("The file was attached.")).toBeVisible();
  await takePicture(page, "item");

  await page.goto(itemsUrl);
  await takePicture(page, "items");
});
