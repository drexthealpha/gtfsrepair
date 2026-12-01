// Times a job inside a browser tab on the published site.
// node bench/tab.mjs https://drexthealpha.github.io/gtfsrepair/ out/tab.json
import { mkdir, writeFile } from "node:fs/promises";
import { cpus } from "node:os";
import { dirname } from "node:path";
import { chromium } from "@playwright/test";

const [url, out] = process.argv.slice(2);
const browser = await chromium.launch();
const rows = [];
for (const label of ["cold", "warm"]) {
  const page = rows.length ? rows.page : await browser.newPage();
  rows.page = page;
  await page.goto(url);
  const started = Date.now();
  const since = () => Math.round((Date.now() - started) / 100) / 10;
  await page.getByRole("button", { name: /Big Blue Bus/ }).click();
  await page.waitForURL(/job\.html\?run=/, { timeout: 120_000 });
  const row = { label, job_page_s: since() };
  await page.waitForFunction(() => document.getElementById("before").textContent === "17", null, {
    timeout: 400_000,
  });
  row.errors_before_s = since();
  await page.waitForFunction(() => document.getElementById("after").textContent === "0", null, {
    timeout: 400_000,
  });
  row.errors_after_s = since();
  await page.getByRole("button", { name: "Verify this certificate" }).click();
  await page.waitForFunction(
    () => document.getElementById("verify-output").textContent.includes("PASS"),
    null,
    { timeout: 400_000 },
  );
  row.verified_s = since();
  rows.push(row);
  console.log(JSON.stringify(row));
}
await mkdir(dirname(out), { recursive: true });
const host = process.env.BENCH_HOST ?? "local";
const body = { at: new Date().toISOString().slice(0, 16) + "Z", host, cpus: cpus().length, url, rows: [...rows] };
await writeFile(out, JSON.stringify(body, null, 1) + "\n");
await browser.close();
