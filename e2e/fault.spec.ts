import { expect, test } from "@playwright/test";

type Demo = { name: string; url: string; sha256: string; choice?: boolean };

test("?fault=429 says in words what happened", async ({ page, request }, info) => {
  test.skip(info.project.name !== "laptop", "one live job is enough");
  test.setTimeout(900_000);
  const demos = (await (await request.get("./demo_feeds.json")).json()) as Demo[];
  const demo = demos.find((item) => item.choice);
  test.skip(!demo, "no demo feed with a choice");
  if (!demo) return;
  await page.goto("./?fault=429");
  await page.getByRole("button", { name: demo.name }).click();
  await page.waitForURL(/\/jobs\/j_|job\.html\?run=/, { timeout: 120_000 });
  await expect(page.locator("#log")).toContainText(/rate limited; waited \d+ s|No Claude key/, {
    timeout: 400_000,
  });
  await expect(page.locator("#after")).not.toHaveText("…", { timeout: 400_000 });
});

test("a fault is refused on any other feed", async ({ request }) => {
  const site = (await (await request.get("./site.json")).json()) as { api: string };
  test.skip(site.api === "none", "a tab has no API");
  const reply = await request.post("/api/jobs?fault=429", {
    data: { feed_url: "https://example.com/x.zip" },
  });
  expect(reply.status()).toBe(400);
  expect(((await reply.json()) as { error: { code: string } }).error.code).toBe("bad_request");
});
