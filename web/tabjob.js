// @ts-check
// Runs one job in this tab: step the state machine, validate what it asks for, keep every checkpoint.

import { JOBS, loadPython, runValidator, sync } from "./engine.js";

export const MAX_ZIP = 25_000_000;
const KEEP = "gtfsrepair-jobs";

/** @param {string} id */
const handle = (id) => `job_${id.replace(/\W/g, "")}`;

/**
 * Stores a feed as a new job and returns its id.
 * @param {Uint8Array} zip
 * @param {string} name
 * @param {string} fault
 * @param {(text: string) => void} say
 * @returns {Promise<string>}
 */
export async function createJob(zip, name, fault, say) {
  const py = await loadPython(say);
  const id = `t_${crypto.randomUUID().slice(0, 12)}`;
  py.FS.writeFile("/feed.zip", zip);
  py.globals.set("job_args", py.toPy([id, name, fault]));
  py.runPython(`
from gtfsrepair.browser import BrowserJob
_job = BrowserJob(f"${JOBS}/{job_args[0]}", job_args[0], "/cassettes")
_job.create("/feed.zip", job_args[1], job_args[2])
_job.db.close()
`);
  await sync(py, false);
  localStorage.setItem(KEEP, JSON.stringify([id, ...known()].slice(0, 5)));
  return id;
}

/** @returns {string[]} */
export function known() {
  return JSON.parse(localStorage.getItem(KEEP) ?? "[]");
}

/**
 * @param {string} id
 * @param {(text: string) => void} say
 * @returns {Promise<any>}
 */
async function open(id, say) {
  const py = await loadPython(say);
  if (!py.FS.analyzePath(`${JOBS}/${id}`).exists) throw new Error("No job with that id is in this browser.");
  if (!py.FS.analyzePath("/cassettes").exists) {
    py.FS.mkdirTree("/cassettes");
    const list = await fetch("./cassettes.json").then((r) => (r.ok ? r.json() : {}));
    for (const [name, body] of Object.entries(list)) {
      py.FS.writeFile(`/cassettes/${name}`, JSON.stringify(body));
    }
  }
  py.globals.set("job_id", id);
  py.runPython(`
from gtfsrepair.browser import BrowserJob
if "${handle(id)}" not in globals():
    ${handle(id)} = BrowserJob(f"${JOBS}/{job_id}", job_id, "/cassettes")
`);
  return py;
}

/**
 * The job as it stands.
 * @param {string} id
 * @param {(text: string) => void} say
 */
export async function readJob(id, say) {
  const py = await open(id, say);
  return JSON.parse(py.runPython(`${handle(id)}.state()`));
}

/**
 * Runs or resumes a job to its end. `show` gets the job after every step.
 * @param {string} id
 * @param {(text: string) => void} say
 * @param {(page: any) => void} show
 */
export async function runJob(id, say, show) {
  const py = await open(id, say);
  for (;;) {
    say("Reading every row");
    await new Promise((done) => setTimeout(done, 30));
    const page = JSON.parse(py.runPython(`${handle(id)}.step()`));
    await sync(py, false);
    show(page);
    if (page.want !== "validate") return;
    const report = await runValidator(py.FS.readFile(page.zip), say);
    py.globals.set("report_args", py.toPy([page.key, report]));
    py.runPython(`${handle(id)}.put_report(report_args[0], report_args[1])`);
    await sync(py, false);
  }
}

/**
 * Logs a change as wrong, in this browser.
 * @param {string} id
 * @param {string} change
 */
export async function feedback(id, change) {
  const py = await open(id, () => {});
  py.runPython(`${handle(id)}.feedback(${JSON.stringify(change)})`);
  await sync(py, false);
}

/**
 * The bytes of a delivered file.
 * @param {string} id
 * @param {string} name
 * @returns {Promise<Uint8Array>}
 */
export async function readFile(id, name) {
  const py = await open(id, () => {});
  return py.FS.readFile(py.runPython(`${handle(id)}.file(${JSON.stringify(name)})`));
}
