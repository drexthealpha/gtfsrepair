// @ts-check
import { add, call, clear, el, fill, footer, link, num, show, site } from "./lib.js";

const here = await site();
const live = here.api === "";
const form = /** @type {HTMLFormElement} */ (el("form"));
const url = /** @type {HTMLInputElement} */ (el("url"));

/** @param {{job_id: string, url: string}} made */
const open = (made) => location.assign(made.url);

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clear();
  const go = /** @type {HTMLButtonElement} */ (el("go"));
  go.disabled = true;
  const demo = demos.find((item) => item.url === url.value);
  const fault = new URLSearchParams(location.search).get("fault") ?? "";
  try {
    if (!live) {
      const zip = await fetchFeed(url.value, demo?.sha256 ?? "");
      if (zip) await inTab(zip, url.value, fault);
      return;
    }
    open(
      await call("/api/jobs", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "idempotency-key": crypto.randomUUID(),
        },
        body: JSON.stringify({ feed_url: url.value, sha256: demo?.sha256 ?? "", fault }),
      }),
    );
  } catch (error) {
    show(error);
  } finally {
    if (document.getElementById("go")) {
      say("");
      go.disabled = false;
    }
  }
});

/** @param {string} text */
function say(text) {
  const box = el("progress");
  box.hidden = !text;
  box.textContent = text;
  box.classList.toggle("busy", Boolean(text));
}

/**
 * Downloads a feed into this tab; a feed too large for a tab goes to a runner.
 * @param {string} address
 * @param {string} sha256
 * @returns {Promise<Uint8Array | null>}
 */
async function fetchFeed(address, sha256) {
  say("Downloading the feed");
  const { MAX_ZIP } = await import("./tabjob.js");
  /** @type {Response} */
  let reply;
  try {
    reply = await fetch(address);
  } catch {
    throw new Error("The feed URL did not return a file to this browser. Download it and choose the zip.");
  }
  if (!reply.ok) throw new Error("The feed URL did not return a file. Check the address and try again.");
  if (Number(reply.headers.get("content-length") ?? 0) > MAX_ZIP) {
    const title = encodeURIComponent(`repair: ${address}`.slice(0, 200));
    location.assign(
      `${here.repo}/issues/new?template=repair.yml&title=${title}&feed_url=${encodeURIComponent(address)}`,
    );
    return null;
  }
  const bytes = new Uint8Array(await reply.arrayBuffer());
  if (sha256) {
    const found = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    const text = [...found].map((b) => b.toString(16).padStart(2, "0")).join("");
    if (text !== sha256) throw new Error("The downloaded feed does not match its pinned sha256, so it was refused.");
  }
  return bytes;
}

/**
 * @param {Uint8Array} zip
 * @param {string} name
 * @param {string} fault
 */
async function inTab(zip, name, fault) {
  const { createJob, MAX_ZIP } = await import("./tabjob.js");
  if (zip.length > MAX_ZIP) throw new Error("The feed is larger than the limit in docs/LIMITS.md.");
  await showJob(`job.html?run=${await createJob(zip, name, fault, say)}`);
}

/**
 * Shows the job page in this document, so the loaded Python and Java are kept.
 * @param {string} address
 */
async function showJob(address) {
  const html = await fetch("./job.html").then((r) => r.text());
  const next = new DOMParser().parseFromString(html, "text/html");
  history.pushState({}, "", address);
  document.title = next.title;
  // Only our own parts: the Java runtime keeps elements of its own in the body.
  for (const part of ["header", "main", "footer"]) {
    const fresh = next.querySelector(part);
    if (fresh) document.querySelector(part)?.replaceWith(document.adoptNode(fresh));
  }
  await import("./job.js");
}
addEventListener("popstate", () => location.reload());

let warmed = false;

/** Loads Python and Java when the visitor shows interest, so the first verdict comes sooner. */
async function warm() {
  if (live) return;
  if (warmed) return;
  warmed = true;
  const engine = await import("./engine.js");
  await engine.warm();
}
for (const kind of ["pointerenter", "focusin"]) form.addEventListener(kind, warm, { once: true });

el("file").addEventListener("change", async () => {
  clear();
  const picked = /** @type {HTMLInputElement} */ (el("file")).files?.[0];
  if (!picked) return;
  if (!live) {
    const bytes = new Uint8Array(await picked.arrayBuffer());
    await inTab(bytes, picked.name, "").catch(show);
    say("");
    return;
  }
  const body = new FormData();
  body.append("feed", picked);
  body.append("name", picked.name);
  await call("/api/uploads", { method: "POST", body }).then(open, show);
});

/** @type {{name: string, url: string, sha256: string}[]} */
const demos = await call("./demo_feeds.json").catch(() => []);
for (const demo of demos) {
  const button = add(el("demos"), "button", demo.name);
  button.addEventListener("pointerenter", warm, { once: true });
  button.addEventListener("click", () => {
    url.value = demo.url;
    form.requestSubmit();
  });
}
el("upload-row").hidden = false;
/** @type {HTMLButtonElement} */ (el("go")).disabled = false;

/** @param {any} data */
function headline(data) {
  el("headline").hidden = false;
  el("headline-text").textContent = data.text;
  fill(
    el("compare"),
    ["", "#Trips lost", "#Changes cited", "Certificate", "#Errors left", "#Dollars"],
    data.rows.map((/** @type {any} */ row) => [
      row.name,
      row.trips_lost ?? "no output",
      row.cited,
      row.certificate,
      row.errors_left ?? "no output",
      row.dollars,
    ]),
  );
  link(el("headline-links"), data.job.name, `job.html?id=${data.job.id}`).className = "button";
}

/** @param {any} data */
function scan(data) {
  el("scan").hidden = false;
  el("scan-text").textContent = data.text;
  fill(
    el("codes"),
    ["Notice", "#Failing feeds", "#Trips in them", "#Repaired to 0 errors"],
    data.codes.map((/** @type {any} */ row) => [row.code, row.feeds, row.trips, row.repaired]),
  );
}

const results = await call("./results.json").catch(() => null);
if (results?.headline) headline(results.headline);
if (results?.scan) scan(results.scan);
const jobs = await call("./recorded/index.json").catch(() => []);
if (jobs.length) {
  el("recorded").hidden = false;
  fill(
    el("jobs"),
    ["Feed", "#Errors before", "#Errors after", "#Trips kept", "#Changes"],
    jobs.map((/** @type {any} */ job) => {
      const name = document.createElement("span");
      link(name, job.name, `./job.html?id=${job.id}`);
      return [name, job.before, job.after, `${num(job.trips[1])} of ${num(job.trips[0])}`, job.changes];
    }),
  );
}
footer(here);
