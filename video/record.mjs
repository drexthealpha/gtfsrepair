// Records one uncut take of the live site in a real browser window, with a real mouse and clipboard.
// xvfb-run -s "-screen 0 1920x1080x24" node video/record.mjs demo|walkthrough out/
// Needs: ffmpeg, xdotool, xclip, Chromium. Writes <name>.raw.mp4 and <name>.steps.json.
import { execFileSync, spawn } from "node:child_process";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { chromium } from "@playwright/test";

const SITE = "https://drexthealpha.github.io/gtfsrepair/";
const [name, out] = process.argv.slice(2);
const x = (...args) => execFileSync("xdotool", args.map(String), { timeout: 10_000 });
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
await mkdir(out, { recursive: true });

const browser = await chromium.launch({
  headless: false,
  channel: "chrome",
  ignoreDefaultArgs: ["--enable-automation"],
  args: ["--window-position=0,0", "--window-size=1920,1080", "--force-device-scale-factor=1.25", "--no-first-run"],
});
const context = await browser.newContext({ viewport: null, colorScheme: "light" });
const page = await context.newPage();
await page.goto("about:blank");
const steps = [];
let started = 0;
const mark = (step, data = {}) => {
  steps.push({ at: Math.round((Date.now() - started) / 100) / 10, step, ...data });
  console.log(JSON.stringify(steps.at(-1)));
};

/** Moves the real mouse over an element and clicks it. */
async function click(locator) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  const at = await page.evaluate(() => ({
    left: window.screenX,
    top: window.screenY + window.outerHeight - window.innerHeight,
    scale: window.devicePixelRatio,
  }));
  const px = Math.round((at.left + box.x + box.width / 2) * at.scale);
  const py = Math.round((at.top + box.y + box.height / 2) * at.scale);
  x("mousemove", px, py);
  await sleep(350);
  x("click", 1);
}

const text = (id) => page.locator(`#${id}`).innerText();
const wait = (id, value) =>
  page.waitForFunction(
    ([key, want]) => document.getElementById(key)?.textContent?.includes(want),
    [id, value],
    { timeout: 400_000 },
  );

const demos = JSON.parse(await readFile("web/demo_feeds.json", "utf8"));
const [lons, blue] = demos;
const count = (demo) => demo.name.match(/([\d,]+) errors/)[1];
await page.goto(SITE);
await page.locator("#url").hover();
await sleep(60_000); // the page has been open for a minute when the take starts

const grab = spawn("ffmpeg", [
  "-y", "-loglevel", "error", "-f", "x11grab", "-framerate", "20", "-video_size", "1920x1080",
  "-draw_mouse", "1", "-i", process.env.DISPLAY, "-c:v", "libx264", "-preset", "ultrafast",
  "-pix_fmt", "yuv420p", `${out}/${name}.raw.mp4`,
], { stdio: ["pipe", "inherit", "inherit"] });
await sleep(1500);
started = Date.now();

const guard = setTimeout(async () => {
  await page.screenshot({ path: `${out}/stuck.png` }).catch(() => {});
  execFileSync("bash", ["-c", `ffmpeg -y -loglevel error -f x11grab -video_size 1920x1080 -i ${process.env.DISPLAY} -frames:v 1 ${out}/screen.png`]);
  console.log("stuck", JSON.stringify(steps));
  process.exit(1);
}, 240_000);

async function repair(feed, before) {
  execFileSync("bash", ["-c", `printf %s '${feed}' | xclip -selection clipboard >/dev/null 2>&1`], {
    stdio: "ignore",
  });
  await click(page.locator("#url"));
  x("key", "ctrl+v");
  mark("paste", { feed });
  await sleep(700);
  await click(page.getByRole("button", { name: "Repair", exact: true }));
  mark("repair");
  await page.waitForURL(/job\.html\?run=/, { timeout: 120_000 });
  mark("job page");
  await wait("before", before);
  mark("before", { errors: await text("before") });
  await wait("after", "0");
  const trips = await text("trips");
  mark("after", { errors: await text("after"), trips });
}

async function verify() {
  await click(page.getByRole("button", { name: "Verify this certificate" }));
  mark("verify");
  await wait("verify-output", "PASS");
  mark("verified", { output: await text("verify-output") });
}

mark("site");
await sleep(1500);
if (name === "demo") {
  await repair(lons.url, count(lons));
  await sleep(1200);
  await click(page.getByRole("link", { name: "output.zip" }));
  mark("download");
  await sleep(600);
  await verify();
  await sleep(2000);
} else {
  await repair(blue.url, count(blue));
  await sleep(2500);
  await verify();
  await sleep(2500);
  const choice = JSON.parse(await readFile("video/choice.json", "utf8").catch(() => "null"));
  if (choice) {
    await page.goto(SITE);
    await sleep(800);
    await click(page.getByRole("button", { name: choice.name }));
    mark("choice run", choice);
    await page.waitForURL(/job\.html\?run=/, { timeout: 120_000 });
    await wait("before", "1");
    mark("before", { errors: await text("before") });
    await wait("after", "0");
    mark("after", { errors: await text("after"), trips: await text("trips") });
    await sleep(2000);
    await page.locator("#changes").scrollIntoViewIfNeeded();
    mark("choice", choice);
    await sleep(6500);
  }
  await page.goto(`${SITE}job.html?id=netherlands`);
  mark("national");
  await wait("trips", "kept");
  mark("national numbers", {
    before: await text("before"),
    after: await text("after"),
    trips: await text("trips"),
    agency: await text("decisions-title"),
  });
  await sleep(4000);
  await page.mouse.wheel(0, 700);
  await sleep(4000);
}
mark("end");
clearTimeout(guard);
grab.stdin.write("q");
await new Promise((done) => grab.on("close", done));
await writeFile(`${out}/${name}.steps.json`, JSON.stringify({ site: SITE, steps }, null, 1) + "\n");
await browser.close();
