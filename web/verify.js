// @ts-check
// Runs tools/verify_certificate.py, unchanged, in this tab, then the official validator JAR on the
// output, and compares its errors with the certificate.

import { loadPython, runValidator } from "./engine.js";

const NAMES = ["input.zip", "output.zip", "changes.json", "certificate.json"];

/**
 * @param {(name: string) => Promise<Uint8Array>} read
 * @param {(text: string) => void} say
 * @returns {Promise<string>}
 */
export async function verifyInBrowser(read, say) {
  const py = await loadPython(say);
  py.FS.mkdirTree("/v/rules");
  /** @type {Record<string, Uint8Array>} */
  const files = {};
  for (const name of NAMES) {
    files[name] = await read(name);
    py.FS.writeFile(`/v/${name}`, files[name]);
  }
  const script = await fetch("./verify_certificate.py").then((r) => r.text());
  const rules = await fetch("./reference.json").then((r) => r.text());
  py.FS.writeFile("/v/verify_certificate.py", script);
  py.FS.writeFile("/v/rules/reference.json", rules);
  say("Replaying every change");
  await new Promise((done) => setTimeout(done, 30));
  /** @type {string[]} */
  const lines = [];
  py.setStdout({ batched: (/** @type {string} */ line) => lines.push(line) });
  py.runPython(`
import sys, runpy
sys.argv = ["verify_certificate.py", *("/v/" + n for n in ${JSON.stringify(NAMES)}),
            "--rules", "/v/rules/reference.json", "--skip-validator"]
try:
    runpy.run_path("/v/verify_certificate.py", run_name="__main__")
except SystemExit:
    pass
`);
  py.setStdout({});
  if (lines.at(-1) !== "PASS") return lines.join("\n");
  lines.pop();
  const report = JSON.parse(await runValidator(files["output.zip"] ?? new Uint8Array(), say));
  /** @type {Record<string, number>} */
  const found = {};
  for (const n of report.notices) if (n.severity === "ERROR") found[n.code] = n.totalNotices;
  const sealed = JSON.parse(new TextDecoder().decode(files["certificate.json"])).errors_after;
  const same =
    Object.keys(found).length === Object.keys(sealed).length &&
    Object.entries(found).every(([code, count]) => sealed[code] === count);
  const total = Object.values(found).reduce((a, b) => a + b, 0);
  lines.push(`validator ${report.summary.validatorVersion}: ${total} errors`);
  lines.push(same ? "PASS" : `MISMATCH: the certificate states ${JSON.stringify(sealed)}`);
  return lines.join("\n");
}
