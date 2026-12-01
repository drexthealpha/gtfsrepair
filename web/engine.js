// @ts-check
// The two engines of a browser job: Python (Pyodide) for the state machine, Java (CheerpJ) for the
// official validator JAR. Both run in this tab. Nothing is sent anywhere.

const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.3/full/";
const CHEERPJ = "https://cjrtnc.leaningtech.com/4.2/loader.js";
export const JAR = "gtfs-validator-9.0.0-cli.jar";
export const JOBS = "/jobs";

/** @type {Promise<any> | null} */
let python = null;
/** @type {Promise<void> | null} */
let java = null;
let runs = 0;

/** @param {any} py @param {boolean} load */
export function sync(py, load) {
  return new Promise((done, fail) =>
    py.FS.syncfs(load, (/** @type {unknown} */ error) => (error ? fail(error) : done(undefined))),
  );
}

/**
 * Python with gtfsrepair installed and the jobs of this browser mounted.
 * @param {(text: string) => void} say
 * @returns {Promise<any>}
 */
export function loadPython(say) {
  python ??= (async () => {
    say("Loading Python into this tab");
    const module = await import(`${PYODIDE}pyodide.mjs`);
    const py = await module.loadPyodide({ indexURL: PYODIDE });
    await py.loadPackage(["pydantic", "httpx", "sqlite3"]);
    const code = await fetch("./gtfsrepair.zip").then((r) => r.arrayBuffer());
    py.unpackArchive(code, "zip", { extractDir: "/app" });
    py.runPython('import sys; sys.path.insert(0, "/app")');
    py.FS.mkdirTree(JOBS);
    py.FS.mount(py.FS.filesystems.IDBFS, {}, JOBS);
    await sync(py, true);
    return py;
  })();
  return python;
}

/** @param {(text: string) => void} say */
export function loadJava(say) {
  java ??= (async () => {
    say("Loading Java into this tab");
    await new Promise((done, fail) => {
      const tag = document.createElement("script");
      tag.src = /** @type {any} */ (window).javaRuntime ?? CHEERPJ;
      tag.onload = () => done(undefined);
      tag.onerror = () => fail(new Error("The Java runtime did not load. Try again."));
      document.head.append(tag);
    });
    await /** @type {any} */ (window).cheerpjInit({ version: 17, status: "none" });
  })();
  return java;
}

/** The validator runs one feed at a time. @type {Promise<unknown>} */
let turn = Promise.resolve();

/**
 * Runs gtfs-validator 9.0.0 on a zip and returns report.json as text.
 * @param {Uint8Array} zip
 * @param {(text: string) => void} say
 * @returns {Promise<string>}
 */
export function runValidator(zip, say) {
  const mine = turn.then(() => validate(zip, say));
  turn = mine.catch(() => {});
  return mine;
}

/** Loads Python, Java and the validator's classes before the visitor needs them. */
export async function warm() {
  void loadPython(() => {}).catch(() => {});
  const tiny = await fetch("./warm.zip").then((r) => r.arrayBuffer());
  await runValidator(new Uint8Array(tiny), () => {}).catch(() => {});
}

/**
 * @param {Uint8Array} zip
 * @param {(text: string) => void} say
 * @returns {Promise<string>}
 */
async function validate(zip, say) {
  await loadJava(say);
  say("Starting the official validator");
  const w = /** @type {any} */ (window);
  runs += 1;
  const name = `/str/feed${runs}.zip`;
  const out = `/files/out${Date.now()}`;
  w.cheerpOSAddStringFile(name, zip);
  const folder = location.pathname.replace(/[^/]*$/, "");
  const started = performance.now();
  const clock = setInterval(
    () => say(`Official validator running in this tab, ${Math.round((performance.now() - started) / 1000)} s`),
    1000,
  );
  try {
    const code = await w.cheerpjRunJar(`/app${folder}${JAR}`, "-i", name, "-o", out, "-t", "1", "-svu");
    if (code !== 0) throw new Error(`The official validator stopped with code ${code}.`);
    const blob = await w.cjFileBlob(`${out}/report.json`);
    return await blob.text();
  } finally {
    clearInterval(clock);
  }
}
