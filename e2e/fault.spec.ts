import { expect, test } from "@playwright/test";

type Demo = { name: string; url: string; sha256: string; choice?: boolean };

for (const [address, log, model] of [
  ["./", /1 choices/, "claude-sonnet-5-5"],
  [
    "./?fault=429",
    /Claude was rate limited; waited \d+ s; then used claude-haiku-5-5/,
    "claude-haiku-5-5",
  ],
] as const) {
  test(`a Claude choice on ${address}`, async ({ page, request }, info) => {
    test.skip(info.project.name !== "laptop", "one live job is enough");
    test.setTimeout(900_000);
    const demos = (await (
      await request.get("./demo_feeds.json")
    ).json()) as Demo[];
    const demo = demos.find((item) => item.choice);
    if (!demo) throw new Error("no demo feed with a choice");
    await page.goto(address);
    await page.getByRole("button", { name: demo.name }).click();
    await page.waitForURL(/\/jobs\/j_|job\.html\?run=/, { timeout: 120_000 });
    await expect(page.locator("#after")).toHaveText("0", { timeout: 400_000 });
    await expect(page.locator("#log")).toContainText(log);
    await expect(page.locator(".change").first()).toContainText(
      `chosen by ${model}`,
    );
  });
}

test("a job killed after its Claude choice resumes without asking again", async ({
  page,
  request,
}, info) => {
  test.skip(info.project.name !== "laptop", "one live job is enough");
  test.setTimeout(900_000);
  const demos = (await (
    await request.get("./demo_feeds.json")
  ).json()) as Demo[];
  const demo = demos.find((item) => item.choice);
  if (!demo) throw new Error("no demo feed with a choice");
  await page.goto("./");
  await page.getByRole("button", { name: demo.name }).click();
  await page.waitForURL(/\/jobs\/j_|job\.html\?run=/, { timeout: 120_000 });
  // The log line is drawn after the step that made the choice has saved it,
  // while the validator runs again.
  await expect(page.locator("#log")).toContainText(/1 choices/, {
    timeout: 400_000,
  });
  await expect(page.locator("#after")).not.toHaveText("0");
  await page.getByRole("button", { name: "Kill worker" }).click();
  await page.getByRole("button", { name: "Kill", exact: true }).click();
  await page
    .getByRole("button", { name: "Resume" })
    .click({ timeout: 120_000 });
  await expect(page.locator("#after")).toHaveText("0", { timeout: 400_000 });
  await expect(page.locator(".change").first()).toContainText(
    "chosen by claude-sonnet-5-5",
  );
  await page.getByRole("link", { name: "Trace" }).click();
  const nodes = page.locator("#nodes");
  await expect(nodes).toContainText("deliver", { timeout: 120_000 });
  await expect(nodes.getByText(/^claude_choose/)).toHaveCount(1);
  const heads = await nodes.locator("th").allTextContents();
  const column = heads.indexOf("Runs") + 1;
  const runs = await nodes.locator(`td:nth-child(${column})`).allTextContents();
  const again = runs.reduce((total, text) => total + Number(text) - 1, 0);
  info.annotations.push({
    type: "finished steps run again",
    description: String(again),
  });
  expect(again).toBe(0);
});

test("a fault is refused on any other feed", async ({ request }) => {
  const site = (await (await request.get("./site.json")).json()) as {
    api: string;
  };
  test.skip(site.api === "none", "a tab has no API");
  const reply = await request.post("/api/jobs?fault=429", {
    data: { feed_url: "https://example.com/x.zip" },
  });
  expect(reply.status()).toBe(400);
  const { error } = (await reply.json()) as {
    error: { code: number; metadata: { next_step: string } };
  };
  expect(error.code).toBe(400);
  expect(error.metadata.next_step).toBeTruthy();
});
