// @ts-check
import { call, el, fill, footer, num, root, show, site, which } from "./lib.js";

const job = which();
el("home").setAttribute("href", root);
el("job-link").setAttribute("href", job.recorded ? `job.html?id=${job.id}` : `/jobs/${job.id}`);

/** @param {any} trace */
function draw(trace) {
  const nodes = trace.nodes;
  const ms = nodes.reduce((/** @type {number} */ a, /** @type {any} */ n) => a + n.ms, 0);
  const dollars = nodes.reduce((/** @type {number} */ a, /** @type {any} */ n) => a + n.dollars, 0);
  el("summary").textContent =
    `${num(nodes.length)} steps · ${(ms / 1000).toFixed(1)} s · $${dollars.toFixed(4)} · ${trace.place}` +
    ` · ${trace.status}`;
  fill(
    el("nodes"),
    ["#Round", "Step", "#ms", "Model", "#Tokens", "#Dollars", "Request", "Output", "Finished"],
    nodes.map((/** @type {any} */ n) => [
      n.round,
      n.node,
      n.ms,
      n.model,
      n.tokens || "",
      n.dollars ? n.dollars.toFixed(5) : "",
      n.request_id,
      n.output_sha256.slice(0, 12),
      n.at,
    ]),
  );
}

try {
  if (job.recorded) {
    draw((await call(`${root}recorded/${job.id}/job.json`)).trace);
  } else {
    const again = async () => {
      const trace = await call(`/api/jobs/${job.id}/trace`);
      draw(trace);
      if (trace.status === "running" || trace.status === "queued") setTimeout(again, 1000);
    };
    await again();
  }
} catch (error) {
  show(error);
}
footer(await site());
