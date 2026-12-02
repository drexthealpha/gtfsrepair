// Where the data comes from: the live API, or a recorded job on GitHub Pages.
import { toast } from "sonner";

export type Site = {
  api: string;
  repo: string;
  commit: string;
  run: string;
  image?: string;
  validator: { version: string; jar_sha256: string };
};

export const inApp = location.pathname.includes("/jobs/");
export const root = inApp ? "/" : "./";

/** An error of the API: its message, and the next step it names. */
export class ApiError extends Error {
  said: string;
  nextStep: string;
  constructor(said: string, nextStep = "") {
    super(nextStep ? `${said} ${nextStep}` : said);
    this.said = said;
    this.nextStep = nextStep;
  }
}

export function num(value: number | undefined | null): string {
  return value === undefined || value === null ? "…" : value.toLocaleString("en-US");
}

export const total = (errors: Record<string, number> | undefined | null) =>
  Object.values(errors ?? {}).reduce((a, b) => a + b, 0);

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function call<T = any>(path: string, init?: RequestInit): Promise<T> {
  const reply = await fetch(path, init);
  const body = await reply.json().catch(() => null);
  if (!reply.ok) {
    const next = body?.error?.metadata?.next_step ?? "";
    const said = body?.error?.message ?? `The server answered ${reply.status}.`;
    throw new ApiError(said, next);
  }
  return body as T;
}

export const text = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** Shows an error as a toast: the sentence, then the next step when the API names one. */
export function notify(error: unknown) {
  if (error instanceof ApiError) toast.error(error.said, { description: error.nextStep || undefined });
  else toast.error(text(error));
}

let fixed: Promise<Site> | null = null;

/** What the app wrote into the page it served: the site facts and the demo feeds. */
export const boot: { site: Site; demos: Demo[] } | null = (() => {
  const found = document.getElementById("boot")?.textContent;
  return found ? JSON.parse(found) : null;
})();

export function site(): Promise<Site> {
  if (boot) return Promise.resolve(boot.site);
  fixed ??= (async () => {
    const here = await fetch(`${root}site.json`).then((r) => r.json());
    if (here.api === "same") {
      const live = await call("/api/version");
      return { ...here, ...live, api: "" };
    }
    return here;
  })();
  return fixed;
}

export type Which = { id: string; kind: "server" | "recorded" | "tab" };

/** The job this page shows: on the server, recorded, or in this tab. */
export function which(): Which {
  const parts = location.pathname.split("/jobs/");
  if (parts[1]) return { id: parts[1].split("/")[0] ?? "", kind: "server" };
  const query = new URLSearchParams(location.search);
  const clean = (value: string | null) => (value ?? "").replace(/[^A-Za-z0-9_-]/g, "");
  if (query.has("run")) return { id: clean(query.get("run")), kind: "tab" };
  return { id: clean(query.get("id")), kind: "recorded" };
}

export const jobHref = (job: Which) =>
  ({ server: `/jobs/${job.id}`, recorded: `job.html?id=${job.id}`, tab: `job.html?run=${job.id}` })[job.kind];

export const traceHref = (job: Which) =>
  ({ server: `/jobs/${job.id}/trace`, recorded: `trace.html?id=${job.id}`, tab: `trace.html?run=${job.id}` })[
    job.kind
  ];

export type Demo = { name: string; url: string; sha256: string; choice?: boolean };
export type Recorded = {
  id: string;
  name: string;
  before: number;
  after: number;
  trips: [number, number];
  changes: number;
  seconds: number;
};
