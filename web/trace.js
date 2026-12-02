// @ts-check
import { call, el, fill, footer, num, root, show, site, which } from "./lib.js";

const job = which();
el("home").setAttribute("href", root);
const back = {
  server: `/jobs/${job.id}`,
  recorded: `job.html?id=${job.id}`,
  tab: `job.html?run=${job.id}`,
};
el("job-link").setAttribute("href", back[job.kind]);

/**
 * A button that starts a new job from one checkpoint id.
 * @param {any} trace
 * @param {any} n
 */
function replay(trace, n) {
  const button = document.createElement("button");
  button.textContent = "Replay from here";
  button.hidden =
    !["done", "failed", "killed"].includes(trace.status) ||
    job.kind === "recorded";
  button.addEventListener("click", async () => {
    try {
      if (job.kind === "tab") {
        const { replayJob } = await import("./tabjob.js");
        const fresh = await replayJob(
          job.id,
          n.checkpoint_id,
          (text) => (el("summary").textContent = text),
        );
        location.href = `job.html?run=${fresh}`;
      } else {
        const made = await call(
          `/api/jobs/${job.id}/replay?checkpoint=${n.checkpoint_id}`,
          { method: "POST" },
        );
        location.href = made.url;
      }
    } catch (error) {
      show(error);
    }
  });
  return button;
}

/** @param {any} trace */
function draw(trace) {
  const nodes = trace.nodes;
  const ms = nodes.reduce(
    (/** @type {number} */ a, /** @type {any} */ n) => a + n.ms,
    0,
  );
  const dollars = nodes.reduce(
    (/** @type {number} */ a, /** @type {any} */ n) => a + n.dollars,
    0,
  );
  el("summary").textContent =
    `${num(nodes.length)} steps · ${(ms / 1000).toFixed(1)} s · $${dollars.toFixed(4)} · ${trace.place}` +
    ` · ${trace.status}`;
  fill(
    el("nodes"),
    [
      "#Checkpoint",
      "#Round",
      "Step",
      "#ms",
      "Model",
      "#Tokens",
      "#Dollars",
      "Request",
      "Input",
      "Output",
      "#Runs",
      "Finished",
      "",
    ],
    nodes.map((/** @type {any} */ n) => [
      n.checkpoint_id ?? "",
      n.round,
      n.node,
      n.ms,
      n.model,
      n.tokens || "",
      n.dollars ? n.dollars.toFixed(5) : "",
      n.request_id,
      n.inputs_sha256.slice(0, 12),
      n.output_sha256.slice(0, 12),
      n.runs ?? "",
      n.at,
      replay(trace, n),
    ]),
  );
}

try {
  if (job.kind === "recorded") {
    draw((await call(`${root}recorded/${job.id}/job.json`)).trace);
  } else if (job.kind === "tab") {
    const { readJob } = await import("./tabjob.js");
    draw(
      (await readJob(job.id, (text) => (el("summary").textContent = text)))
        .trace,
    );
  } else {
    const again = async () => {
      const trace = await call(`/api/jobs/${job.id}/trace`);
      draw(trace);
      if (trace.status === "running" || trace.status === "queued")
        setTimeout(again, 1000);
    };
    await again();
  }
} catch (error) {
  show(error);
}
footer(await site());
