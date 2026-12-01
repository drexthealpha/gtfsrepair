// Times a job inside a browser tab on the published site.
// node bench/tab.mjs https://drexthealpha.github.io/gtfsrepair/ out/tab.json
import { mkdir, writeFile } from "node:fs/promises";
import { cpus } from "node:os";
import { dirname } from "node:path";
import { chromium } from "@playwright/test";

const [url, out] = process.argv.slice(2);
const browser = await chromium.launch();
const runtime = process.env.JAVA_RUNTIME;
const rows = [];
const feeds = [
  { label: "Lons, cold", name: /Lons/, before: "1,381" },
  { label: "Lons, warm", name: /Lons/, before: "1,381" },
  { label: "Big Blue Bus, warm", name: /Big Blue Bus/, before: "17" },
];
for (const { label, name, before } of feeds) {
  const page = rows.length ? rows.page : await browser.newPage();
  if (runtime && !rows.length) await page.addInitScript((src) => (window.javaRuntime = src), runtime);
  rows.page = page;
  await page.goto(url);
  const started = Date.now();
  const since = () => Math.round((Date.now() - started) / 100) / 10;
  await page.getByRole("button", { name }).click();
  await page.waitForURL(/job\.html\?run=/, { timeout: 120_000 });
  const row = { label, job_page_s: since() };
  await page.waitForFunction(
    (text) => document.getElementById("before").textContent === text,
    before,
    { timeout: 400_000 },
  );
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
