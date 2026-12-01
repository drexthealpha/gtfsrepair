// @ts-check
import { add, call, clear, el, fill, footer, link, num, root, show, site, which } from "./lib.js";

const job = which();
const api = `/api/jobs/${job.id}`;
const FILES = ["output.zip", "changes.json", "certificate.json", "agency_decisions.json"];
let seen = 0;
let shown = 0;
/** @type {any} */
let recorded = null;

/** @param {Record<string, number>} errors */
const total = (errors) => Object.values(errors ?? {}).reduce((a, b) => a + b, 0);

/** @param {any} data */
function draw(data) {
  el("source").textContent = data.request?.feed_url || data.request?.name || data.job_id;
  const result = data.result ?? {};
  const running = data.status === "running" || data.status === "queued";
  el("kill").hidden = !running || job.recorded;
  el("resume").hidden = job.recorded || !(data.status === "killed" || data.status === "failed");
  if (result.error) show(result.error.message);
  if (data.status !== "done") return;
  el("before").textContent = num(total(result.errors_before));
  el("after").textContent = num(total(result.errors_after));
  const [was, now] = result.trips;
  el("trips").textContent = `${num(now)} of ${num(was)} trips kept · ${num(result.changes)} changes`;
  el("verify").hidden = false;
  codes(result);
  files();
}

/** @param {any} result */
function codes(result) {
  const names = [...new Set([...Object.keys(result.errors_before), ...Object.keys(result.errors_after)])];
  el("codes-section").hidden = names.length === 0;
  fill(
    el("codes"),
    ["Notice", "#Before", "#After"],
    names.map((name) => [name, result.errors_before[name] ?? 0, result.errors_after[name] ?? 0]),
  );
}

function files() {
  const box = el("files");
  if (box.childElementCount) return;
  for (const name of FILES) {
    const href = job.recorded ? `${root}recorded/${job.id}/${name}` : `${api}/files/${name}`;
    link(box, name, href).className = "button";
  }
}

/** @param {{seq: number, node: string, text: string}[]} events */
function log(events) {
  const last = events.filter((item) => item.node === "validate" || item.node === "revalidate");
  const first = last[0]?.text.match(/^([\d,]+) errors/);
  if (first?.[1] && el("before").textContent === "…") el("before").textContent = first[1];
  for (const item of events) {
    const line = add(el("log"), "li");
    add(line, "span", item.node, "mono");
    add(line, "span", item.text);
    seen = Math.max(seen, item.seq);
  }
}

async function changes() {
  const page = job.recorded
    ? { changes: recorded.changes.slice(shown, shown + 50) }
    : await call(`${api}/changes?start=${shown}`);
  const count = recorded?.job.result.changes ?? (await call(api)).result.changes;
  el("changes-section").hidden = count === 0;
  el("changes-title").textContent = `${num(count)} changes`;
  for (const item of page.changes) change(item);
  shown += page.changes.length;
  el("more").hidden = page.changes.length === 0 || shown >= count;
}

/** @param {any} item */
function change(item) {
  const box = add(el("changes"), "div", "", "change");
  const head = add(box, "div");
  add(head, "b", `${item.file} row ${item.csv_row_number} `);
  add(head, "span", item.field === "*" ? "whole row" : item.field, "mono");
  const values = add(box, "div", "", "values");
  if (item.old_value) add(values, "del", item.old_value);
  values.append(" → ");
  add(values, "ins", item.new_value || (item.field === "*" ? "removed" : "empty"));
  add(box, "div", item.explanation || item.evidence);
  const rule = add(box, "div");
  add(rule, "q", item.rule_quote);
  rule.append(" ");
  link(rule, "rule", item.gtfs_reference_url);
  rule.append(" · ");
  link(rule, item.notice_code, item.notice_url);
  if (item.method === "claude_choice") {
    const labels = item.candidates.map((/** @type {any} */ c) => c.label).join(" / ");
    add(box, "div", `chosen by ${item.model} from: ${labels}`);
  }
  if (!job.recorded) {
    const wrong = add(box, "button", "Wrong fix");
    wrong.addEventListener("click", async () => {
      await call(`${api}/feedback/${item.change_id}`, { method: "POST" }).catch(show);
      wrong.textContent = "Logged";
      wrong.setAttribute("disabled", "");
    });
  }
}

/** @param {any[]} items */
function decisions(items) {
  el("decisions-section").hidden = items.length === 0;
  el("decisions-title").textContent = `${num(items.length)} for the agency to decide`;
  fill(
    el("decisions"),
    ["File", "Field", "Value", "Why", "Options"],
    items.slice(0, 100).map((d) => [d.file, d.field, d.value, d.reason, d.options.join(" / ")]),
  );
}

async function verify() {
  clear();
  const button = /** @type {HTMLButtonElement} */ (el("verify"));
  const out = el("verify-output");
  button.disabled = true;
  out.hidden = false;
  out.textContent = "…";
  try {
    if (job.recorded) {
      const { verifyInBrowser } = await import("./verify.js");
      out.textContent = await verifyInBrowser(job.id, (/** @type {string} */ t) => {
        out.textContent = t;
      });
    } else {
      const done = await call(`${api}/verify`, { method: "POST" });
      out.textContent = `${done.output}${done.seconds} s`;
    }
    out.className = /\bPASS\b/.test(out.textContent) ? "pass" : "fail";
  } catch (error) {
    out.hidden = true;
    show(error);
  } finally {
    button.disabled = false;
  }
}

async function poll() {
  try {
    const data = await call(api);
    log(await call(`${api}/events?after=${seen}`));
    draw(data);
    if (data.status === "done") {
      if (shown === 0) {
        await changes();
        const asked = await fetch(`${api}/files/agency_decisions.json`);
        decisions(await asked.json());
      }
      if (data.result.explanations) return;
    }
    if (data.status === "failed") return;
  } catch (error) {
    show(error);
    return;
  }
  setTimeout(poll, 700);
}

for (const name of ["kill", "resume"]) {
  el(name).addEventListener("click", async () => {
    clear();
    await call(`${api}/${name}`, { method: "POST" }).catch(show);
    setTimeout(poll, 300);
  });
}
el("verify").addEventListener("click", verify);
el("more").addEventListener("click", () => void changes());
el("home").setAttribute("href", root);
el("trace-link").setAttribute(
  "href",
  job.recorded ? `trace.html?id=${job.id}` : `/jobs/${job.id}/trace`,
);

if (job.recorded) {
  recorded = await call(`${root}recorded/${job.id}/job.json`);
  log(recorded.events);
  draw(recorded.job);
  await changes();
  decisions(recorded.decisions);
} else {
  await poll();
}
footer(await site());
