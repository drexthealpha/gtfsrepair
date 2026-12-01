import { expect, test } from "@playwright/test";

type Demo = { name: string; url: string; sha256: string; choice?: boolean };

for (const [address, log, model] of [
  ["./", /1 choices/, "claude-sonnet-5-5"],
  ["./?fault=429", /Claude was rate limited; waited \d+ s; then used claude-haiku-5-5/, "claude-haiku-5-5"],
] as const) {
  test(`a Claude choice on ${address}`, async ({ page, request }, info) => {
    test.skip(info.project.name !== "laptop", "one live job is enough");
    test.setTimeout(900_000);
    const demos = (await (await request.get("./demo_feeds.json")).json()) as Demo[];
    const demo = demos.find((item) => item.choice);
    if (!demo) throw new Error("no demo feed with a choice");
    await page.goto(address);
    await page.getByRole("button", { name: demo.name }).click();
    await page.waitForURL(/\/jobs\/j_|job\.html\?run=/, { timeout: 120_000 });
    await expect(page.locator("#after")).toHaveText("0", { timeout: 400_000 });
    await expect(page.locator("#log")).toContainText(log);
    await expect(page.locator(".change").first()).toContainText(`chosen by ${model}`);
  });
}

test("a fault is refused on any other feed", async ({ request }) => {
  const site = (await (await request.get("./site.json")).json()) as { api: string };
  test.skip(site.api === "none", "a tab has no API");
  const reply = await request.post("/api/jobs?fault=429", {
    data: { feed_url: "https://example.com/x.zip" },
  });
  expect(reply.status()).toBe(400);
  expect(((await reply.json()) as { error: { code: string } }).error.code).toBe("bad_request");
});
