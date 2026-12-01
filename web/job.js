// @ts-check
import { add, call, clear, el, fill, footer, link, num, root, show, site, which } from "./lib.js";

const job = which();
const api = `/api/jobs/${job.id}`;
const FILES = ["output.zip", "changes.json", "certificate.json", "agency_decisions.json"];
const PAGE = 50;
let seen = 0;
let shown = 0;
/** @type {any[]} */
let held = [];

/** @param {Record<string, number>} errors */
const total = (errors) => Object.values(errors ?? {}).reduce((a, b) => a + b, 0);

/** @param {any} data */
function draw(data) {
  el("source").textContent = data.request?.feed_url || data.request?.name || data.job_id;
  const result = data.result ?? {};
  const running = data.status === "running" || data.status === "queued";
  el("kill").hidden = !running || job.kind === "recorded";
  el("resume").hidden = job.kind !== "server" || !["killed", "failed"].includes(data.status);
  if (result.error) show(result.error.message);
  if (data.status !== "done") return;
  el("before").textContent = num(total(result.errors_before));
  el("after").textContent = num(total(result.errors_after));
  const [was, now] = result.trips;
  el("trips").textContent = `${num(now)} of ${num(was)} trips kept · ${num(result.changes)} changes`;
  el("verify").hidden = false;
  codes(result);
  void files();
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

async function files() {
  const box = el("files");
  if (box.childElementCount) return;
  for (const name of FILES) {
    if (job.kind === "tab") {
      const { readFile } = await import("./tabjob.js");
      const bytes = await readFile(job.id, name);
      const made = link(box, name, "./");
      made.href = URL.createObjectURL(new Blob([new Uint8Array(bytes)]));
      made.download = `${job.id}-${name}`;
      made.className = "button";
      continue;
    }
    const href = job.kind === "recorded" ? `${root}recorded/${job.id}/${name}` : `${api}/files/${name}`;
    if (job.kind === "recorded") {
      const there = await fetch(href, { method: "HEAD" });
      if (!there.ok) continue;
    }
    link(box, name, href).className = "button";
  }
}

/** @param {{seq: number, node: string, text: string}[]} events */
function log(events) {
  for (const item of events) {
    if (item.seq <= seen) continue;
    const first = item.node === "validate" ? item.text.match(/^([\d,]+) errors/) : null;
    if (first?.[1] && el("before").textContent === "…") el("before").textContent = first[1];
    const line = add(el("log"), "li");
    add(line, "span", item.node, "mono");
    add(line, "span", item.text);
    seen = item.seq;
  }
}

/** @param {number} count */
async function changes(count) {
  const page =
    job.kind === "server"
      ? (await call(`${api}/changes?start=${shown}`)).changes
      : held.slice(shown, shown + PAGE);
  el("changes-section").hidden = count === 0;
  el("changes-title").textContent = `${num(count)} changes`;
  for (const item of page) change(item);
  shown += page.length;
  const last = job.kind === "server" ? count : held.length;
  el("more").hidden = page.length === 0 || shown >= last;
}

/** @param {any} item */
function change(item) {
  const box = add(el("changes"), "div", "", "change");
  const head = add(box, "div");
  add(head, "b", item.csv_row_number ? `${item.file} row ${item.csv_row_number} ` : `${item.file} new row `);
  if (item.field !== "*") add(head, "span", item.field, "mono");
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
  if (job.kind !== "recorded") {
    const wrong = add(box, "button", "Wrong fix");
    wrong.addEventListener("click", async () => {
      if (job.kind === "server") {
        await call(`${api}/feedback/${item.change_id}`, { method: "POST" }).catch(show);
      } else {
        await (await import("./tabjob.js")).feedback(job.id, item.change_id).catch(show);
      }
      wrong.textContent = job.kind === "server" ? "Logged" : "Logged in this browser";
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

/** @param {string} text */
function say(text) {
  const box = el("progress");
  box.hidden = !text;
  box.textContent = text;
  box.classList.toggle("busy", Boolean(text));
}

/** @param {string} name @returns {Promise<Uint8Array>} */
async function bytesOf(name) {
  if (job.kind === "tab") return (await import("./tabjob.js")).readFile(job.id, name);
  const reply = await fetch(`${root}recorded/${job.id}/${name}`);
  if (!reply.ok) throw new Error(`This feed is too large for a browser. Run: python tools/verify_certificate.py`);
  return new Uint8Array(await reply.arrayBuffer());
}

async function verify() {
  clear();
  const button = /** @type {HTMLButtonElement} */ (el("verify"));
  const out = el("verify-output");
  button.disabled = true;
  try {
    if (job.kind === "server") {
      out.textContent = "…";
      const done = await call(`${api}/verify`, { method: "POST" });
      out.textContent = `${done.output}${done.seconds} s`;
    } else {
      const { verifyInBrowser } = await import("./verify.js");
      out.textContent = await verifyInBrowser(bytesOf, say);
    }
    out.hidden = false;
    out.className = /\bPASS\b/.test(out.textContent) ? "pass" : "fail";
  } catch (error) {
    out.hidden = true;
    show(error);
  } finally {
    say("");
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
        await changes(data.result.changes);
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

/** @param {any} page */
function drawTab(page) {
  log(page.events);
  draw(page.job);
  if (page.want !== "done" && page.job.status !== "done") return;
  say("");
  held = page.changes ?? [];
  if (shown === 0) void changes(page.job.result.changes);
  decisions(page.decisions ?? []);
}

async function inTab() {
  const { readJob, runJob } = await import("./tabjob.js");
  const { loadJava } = await import("./engine.js");
  void loadJava(() => {}).catch(() => {});
  const start = async () => {
    el("resume").hidden = true;
    await runJob(job.id, say, drawTab).catch((error) => {
      say("");
      show(error);
    });
  };
  const page = await readJob(job.id, say);
  const fresh = page.trace.nodes.length === 0;
  drawTab(page);
  say("");
  el("kill").addEventListener("click", () => location.reload());
  if (page.job.status === "done" || page.job.status === "failed") return;
  if (fresh) {
    await start();
    return;
  }
  el("kill").hidden = true;
  el("resume").hidden = false;
  const kept = page.trace.nodes.length;
  add(add(el("log"), "li"), "span", `Worker killed. ${kept} finished steps are kept.`);
  el("resume").addEventListener("click", start);
}

if (job.kind === "server") {
  for (const name of ["kill", "resume"]) {
    el(name).addEventListener("click", async () => {
      clear();
      await call(`${api}/${name}`, { method: "POST" }).catch(show);
      setTimeout(poll, 300);
    });
  }
}
el("verify").addEventListener("click", verify);
el("more").addEventListener("click", () => {
  const text = el("changes-title").textContent ?? "0";
  void changes(Number(text.replace(/\D/g, "")));
});
el("home").setAttribute("href", root);
const traces = {
  server: `/jobs/${job.id}/trace`,
  recorded: `trace.html?id=${job.id}`,
  tab: `trace.html?run=${job.id}`,
};
el("trace-link").setAttribute("href", traces[job.kind]);
footer(await site());

try {
  if (job.kind === "recorded") {
    const data = await call(`${root}recorded/${job.id}/job.json`);
    held = data.changes;
    log(data.events);
    draw(data.job);
    await changes(data.job.result.changes);
    decisions(data.decisions);
  } else if (job.kind === "tab") {
    await inTab();
  } else {
    await poll();
  }
} catch (error) {
  say("");
  show(error);
}
