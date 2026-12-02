import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";

test.describe.configure({ mode: "serial" });

test("Big Blue Bus: 17 errors to 0, trips kept, zip downloads, certificate verifies", async ({
  page,
}) => {
  test.setTimeout(900_000);
  await page.goto("./");
  await page.getByRole("button", { name: /Big Blue Bus/ }).click();
  await page.waitForURL(/\/jobs\/j_|job\.html\?run=/, { timeout: 120_000 });
  await expect(page.locator("#after")).toHaveText("0", { timeout: 400_000 });
  await expect(page.locator("#before")).toHaveText("17");
  await expect(page.locator("#trips")).toContainText(
    "3,277 of 3,277 trips kept",
  );

  await page.getByRole("tab", { name: "Certificate" }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "output.zip" }).click();
  const path = await (await download).path();
  const bytes = await readFile(path);
  expect(bytes.subarray(0, 2).toString()).toBe("PK");

  await page.getByRole("button", { name: "Verify this certificate" }).click();
  await expect(page.locator("#verify-output")).toContainText("PASS", {
    timeout: 400_000,
  });
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: /Changes/ }).click();

  const change = page.locator(".change").first();
  await expect(change.locator("q")).not.toBeEmpty();
  await expect(change.getByRole("link", { name: "rule" })).toHaveAttribute(
    "href",
    /gtfs\.org\/documentation\/schedule\/reference\/#/,
  );

  await page.getByRole("link", { name: "Trace" }).click();
  await expect(page.locator("#nodes")).toContainText("repair(duplicates)", {
    timeout: 120_000,
  });
});

test("a killed job resumes and skips its finished steps", async ({
  page,
}, info) => {
  test.skip(info.project.name !== "laptop", "one live job is enough");
  test.setTimeout(900_000);
  await page.goto("./");
  await page.getByRole("button", { name: /Lons/ }).click();
  await page.waitForURL(/\/jobs\/j_|job\.html\?run=/, { timeout: 120_000 });
  await expect(page.locator("#before")).toHaveText("1,381", {
    timeout: 400_000,
  });
  await page.getByRole("button", { name: "Kill worker" }).click();
  await page.getByRole("button", { name: "Kill", exact: true }).click();
  await page
    .getByRole("button", { name: "Resume" })
    .click({ timeout: 120_000 });
  await expect(page.locator("#after")).toHaveText("0", { timeout: 400_000 });
  await page.getByRole("link", { name: "Trace" }).click();
  const nodes = page.locator("#nodes");
  await expect(nodes).toContainText("deliver", { timeout: 120_000 });
  await expect(nodes.getByText("unpack_guard", { exact: true })).toHaveCount(1);
  const heads = await nodes.locator("th").allTextContents();
  const column = heads.indexOf("Runs") + 1;
  const runs = await nodes.locator(`td:nth-child(${column})`).allTextContents();
  expect(runs.length).toBeGreaterThan(5);
  const again = runs.reduce((total, text) => total + Number(text) - 1, 0);
  info.annotations.push({
    type: "finished steps run again",
    description: String(again),
  });
  expect(again).toBe(0);
});

test("a finished job replays from an earlier checkpoint id", async ({
  page,
}, info) => {
  test.skip(info.project.name !== "laptop", "one live job is enough");
  test.setTimeout(900_000);
  await page.goto("./");
  await page.getByRole("button", { name: /Lons/ }).click();
  await page.waitForURL(/\/jobs\/j_|job\.html\?run=/, { timeout: 120_000 });
  await expect(page.locator("#after")).toHaveText("0", { timeout: 400_000 });
  const first = page.url();
  await page.getByRole("link", { name: "Trace" }).click();
  const nodes = page.locator("#nodes");
  const row = nodes.locator("tr", {
    has: page.getByRole("cell", { name: "validate", exact: true }),
  });
  await row
    .getByRole("button", { name: "Replay from here" })
    .click({ timeout: 120_000 });
  await page.getByRole("button", { name: "Start replay" }).click();
  await page.waitForURL(
    (url) =>
      url.toString() !== first &&
      /job\.html\?run=|\/jobs\/j_/.test(url.toString()),
    {
      timeout: 120_000,
    },
  );
  await expect(page.locator("#log")).toContainText("Replay of", {
    timeout: 120_000,
  });
  await expect(page.locator("#after")).toHaveText("0", { timeout: 400_000 });
  await page.getByRole("link", { name: "Trace" }).click();
  await expect(nodes).toContainText("deliver", { timeout: 120_000 });
  const heads = await nodes.locator("th").allTextContents();
  const runs = await nodes
    .locator(`td:nth-child(${heads.indexOf("Runs") + 1})`)
    .allTextContents();
  const again = runs.reduce((total, text) => total + Number(text) - 1, 0);
  info.annotations.push({
    type: "finished steps run again",
    description: String(again),
  });
  expect(again).toBe(0);
});

test("a bad address gets one plain sentence", async ({ page }) => {
  await page.goto("./");
  await page.getByLabel("Feed URL").fill("https://example.invalid/feed.zip");
  await page.getByRole("button", { name: "Repair", exact: true }).click();
  await expect(page.locator("#message")).toContainText(
    "The feed URL did not return a file",
    {
      timeout: 60_000,
    },
  );
});

test("the front page fits the screen", async ({ page }) => {
  await page.goto("./");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const wide = await page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
  expect(wide).toBeLessThanOrEqual(0);
  await expect(page.locator("#footer")).toContainText("gtfs-validator 9.0.0");
});

test("the host is ready", async ({ page, request }, info) => {
  test.skip(info.project.name !== "laptop", "one check is enough");
  test.setTimeout(300_000);
  const site = (await (await request.get("./site.json")).json()) as {
    api: string;
  };
  if (site.api === "none") {
    await page.goto("./health.html");
    await expect(page.locator("#summary")).toHaveText("Ready", {
      timeout: 240_000,
    });
  } else {
    expect((await request.get("/health/readiness")).status()).toBe(200);
    expect((await request.get("/health/liveliness")).status()).toBe(200);
    expect((await request.get("/health/models")).status()).toBe(200);
  }
});
