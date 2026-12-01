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
      const title = encodeURIComponent(`repair: ${url.value}`.slice(0, 200));
      const body = encodeURIComponent(url.value);
      location.assign(`${here.repo}/issues/new?template=repair.yml&title=${title}&feed_url=${body}`);
      return;
    }
    open(
      await call("/api/jobs", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ feed_url: url.value, sha256: demo?.sha256 ?? "", fault }),
      }),
    );
  } catch (error) {
    show(error);
  } finally {
    go.disabled = false;
  }
});

el("file").addEventListener("change", async () => {
  clear();
  const picked = /** @type {HTMLInputElement} */ (el("file")).files?.[0];
  if (!picked) return;
  const body = new FormData();
  body.append("feed", picked);
  body.append("name", picked.name);
  await call("/api/uploads", { method: "POST", body }).then(open, show);
});

/** @type {{name: string, url: string, sha256: string}[]} */
const demos = await call("./demo_feeds.json").catch(() => []);
for (const demo of demos) {
  const button = add(el("demos"), "button", demo.name);
  button.addEventListener("click", () => {
    url.value = demo.url;
    form.requestSubmit();
  });
}
el("upload-row").hidden = !live;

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
