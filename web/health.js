// @ts-check
// Readiness of this host: the visitor's tab. Every check runs now; a failed one is named.

import { loadJava, loadPython, JAR } from "./engine.js";
import { call, el, fill, footer, show, site } from "./lib.js";

const here = await site();
if (here.api === "") location.assign("/health/readiness");
/** @type {string[][]} */
const rows = [];

/**
 * @param {string} name
 * @param {() => Promise<string>} work  returns what it found; throws when the check fails
 */
async function check(name, work) {
  const started = performance.now();
  let state = "ok";
  let found = "";
  try {
    found = await work();
  } catch (error) {
    state = "failed";
    found = error instanceof Error ? error.message : String(error);
  }
  rows.push([name, state, found, `${Math.round(performance.now() - started)}`]);
  fill(el("checks"), ["Check", "State", "Found", "#ms"], rows);
}

/** @param {string} text */
const say = (text) => {
  el("progress").hidden = !text;
  el("progress").textContent = text;
};

try {
  await check("site", async () => `commit ${here.commit.slice(0, 12)}`);
  await check("validator JAR sha256", async () => {
    const bytes = await fetch(`./${JAR}`).then((r) => r.arrayBuffer());
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    const text = [...hash].map((b) => b.toString(16).padStart(2, "0")).join("");
    if (text !== here.validator.jar_sha256) throw new Error(`found ${text}`);
    return text.slice(0, 16);
  });
  await check("Python", async () => {
    const py = await loadPython(say);
    return py.runPython("import sys; import gtfsrepair.browser; sys.version.split()[0]");
  });
  await check("Java", async () => {
    await loadJava(say);
    return "17";
  });
  await check("job storage", async () => {
    const { quota = 0, usage = 0 } = await navigator.storage.estimate();
    const free = Math.round((quota - usage) / 1e6);
    if (free < 200) throw new Error(`${free} MB free`);
    return `${free} MB free`;
  });
  await check("feed host", async () => {
    const demos = await call("./demo_feeds.json");
    const reply = await fetch(demos[0].url, { method: "HEAD" });
    if (!reply.ok) throw new Error(`answered ${reply.status}`);
    return new URL(demos[0].url).host;
  });
  await check("Claude replies", async () => {
    const list = await fetch("./cassettes.json").then((r) => (r.ok ? r.json() : {}));
    return `${Object.keys(list).length} recorded; other choices go to the agency`;
  });
  say("");
  const failed = rows.filter((row) => row[1] !== "ok").map((row) => row[0]);
  el("summary").textContent = failed.length ? `Not ready: ${failed.join(", ")}` : "Ready";
  el("summary").className = failed.length ? "big fail" : "big pass";
} catch (error) {
  show(error);
}
footer(here);
