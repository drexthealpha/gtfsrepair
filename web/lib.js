// @ts-check
// Where the data comes from: the live API, or a recorded job on GitHub Pages.

/** @typedef {{api: string, repo: string, commit: string, run: string, validator: {version: string, jar_sha256: string}}} Site */

export const inApp = location.pathname.includes("/jobs/");
export const root = inApp ? "/" : "./";

/**
 * @param {string} id
 * @returns {HTMLElement}
 */
export function el(id) {
  const found = document.getElementById(id);
  if (!found) throw new Error(`no element ${id}`);
  return found;
}

/**
 * @param {number | undefined} value
 * @returns {string}
 */
export function num(value) {
  return value === undefined ? "…" : value.toLocaleString("en-US");
}

/**
 * Adds a child element with text only, so feed text is never read as HTML.
 * @param {Element} parent
 * @param {string} tag
 * @param {string} [text]
 * @param {string} [cls]
 * @returns {HTMLElement}
 */
export function add(parent, tag, text = "", cls = "") {
  const child = document.createElement(tag);
  child.textContent = text;
  if (cls) child.className = cls;
  parent.append(child);
  return child;
}

/**
 * @param {Element} parent
 * @param {string} text
 * @param {string} href
 * @returns {HTMLAnchorElement}
 */
export function link(parent, text, href) {
  const child = /** @type {HTMLAnchorElement} */ (add(parent, "a", text));
  if (/^(https:|\.|\/)/.test(href)) child.href = href;
  return child;
}

/**
 * @param {Element} table
 * @param {string[]} heads  a head that starts with # is a number column
 * @param {(string | number | Node)[][]} rows
 */
export function fill(table, heads, rows) {
  table.replaceChildren();
  const top = add(add(table, "thead"), "tr");
  for (const head of heads) add(top, "th", head.replace(/^#/, ""), head.startsWith("#") ? "n" : "");
  const body = add(table, "tbody");
  for (const row of rows) {
    const line = add(body, "tr");
    row.forEach((cell, at) => {
      const box = add(line, "td", "", (heads[at] ?? "").startsWith("#") ? "n" : "");
      if (cell instanceof Node) box.append(cell);
      else box.textContent = typeof cell === "number" ? num(cell) : cell;
    });
  }
}

/**
 * @param {string} path
 * @param {RequestInit} [init]
 * @returns {Promise<any>}
 */
export async function call(path, init) {
  const reply = await fetch(path, init);
  const body = await reply.json().catch(() => null);
  if (!reply.ok) {
    const next = body?.error?.metadata?.next_step;
    const said = body?.error?.message ?? `The server answered ${reply.status}.`;
    throw new Error(next ? `${said} ${next}` : said);
  }
  return body;
}

/** @param {unknown} error */
export function show(error) {
  const box = el("message");
  box.hidden = false;
  box.textContent = error instanceof Error ? error.message : String(error);
}

export function clear() {
  el("message").hidden = true;
}

/** @returns {Promise<Site>} */
export async function site() {
  const fixed = await fetch(`${root}site.json`).then((r) => r.json());
  if (fixed.api === "same") {
    const live = await call("/api/version");
    return { ...fixed, ...live, api: "" };
  }
  return fixed;
}

/** @param {Site & {image?: string}} here */
export function footer(here) {
  const box = el("footer");
  box.replaceChildren();
  link(box, `commit ${here.commit.slice(0, 12)}`, `${here.repo}/commit/${here.commit}`);
  if (here.run) {
    box.append(" · ");
    link(box, "CI run", here.run);
  }
  if (here.image) box.append(` · ${here.image}`);
  box.append(` · gtfs-validator ${here.validator.version} · JAR ${here.validator.jar_sha256}`);
}

/**
 * The job this page shows: on the server, recorded, or in this tab.
 * @returns {{id: string, kind: "server" | "recorded" | "tab"}}
 */
export function which() {
  const parts = location.pathname.split("/jobs/");
  if (parts[1]) return { id: parts[1].split("/")[0] ?? "", kind: "server" };
  const query = new URLSearchParams(location.search);
  const clean = (/** @type {string | null} */ text) => (text ?? "").replace(/[^A-Za-z0-9_-]/g, "");
  if (query.has("run")) return { id: clean(query.get("run")), kind: "tab" };
  return { id: clean(query.get("id")), kind: "recorded" };
}
