// @ts-check
// Runs tools/verify_certificate.py, unchanged, in the visitor's own browser with Pyodide.
// Every check runs except the last one, which needs Java; the command for that one is printed.

const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.28.0/full/";
const NAMES = ["input.zip", "output.zip", "changes.json", "certificate.json"];

/** @type {Promise<any> | null} */
let engine = null;

function load() {
  engine ??= import(/* @vite-ignore */ `${PYODIDE}pyodide.mjs`).then((m) =>
    m.loadPyodide({ indexURL: PYODIDE }),
  );
  return engine;
}

/**
 * @param {string} id
 * @param {(text: string) => void} say
 * @returns {Promise<string>}
 */
export async function verifyInBrowser(id, say) {
  say("loading Python into this page");
  const py = await load();
  py.FS.mkdirTree("/v/rules");
  const wanted = NAMES.map((name) => [`recorded/${id}/${name}`, `/v/${name}`]);
  wanted.push(["verify_certificate.py", "/v/verify_certificate.py"]);
  wanted.push(["reference.json", "/v/rules/reference.json"]);
  for (const [from, to] of wanted) {
    say(`reading ${from}`);
    const reply = await fetch(`./${from}`);
    if (!reply.ok) throw new Error(`${from} is not published for this job; download and run the script.`);
    py.FS.writeFile(to, new Uint8Array(await reply.arrayBuffer()));
  }
  say("replaying every change");
  /** @type {string[]} */
  const lines = [];
  py.setStdout({ batched: (/** @type {string} */ line) => lines.push(line) });
  await py.runPythonAsync(`
import sys, runpy
sys.argv = ["verify_certificate.py", *("/v/" + n for n in ${JSON.stringify(NAMES)}),
            "--rules", "/v/rules/reference.json", "--skip-validator"]
try:
    runpy.run_path("/v/verify_certificate.py", run_name="__main__")
except SystemExit:
    pass
`);
  return (
    `${lines.join("\n")}\n\nran in this browser; to rerun the official validator too:\n` +
    `python verify_certificate.py ${NAMES.join(" ")}`
  );
}
