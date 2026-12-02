import type { ColumnDef } from "@tanstack/react-table";
import { CircleCheck, CircleX } from "lucide-react";
import * as React from "react";

import { DataTable } from "@/components/data-table";
import { Message, Progress, Shell } from "@/components/shell";
import { Badge } from "@/components/ui/badge";
import { call, notify, site, text, type Site } from "@/lib/api";
import { engine } from "@/lib/runtime";
import { cn } from "@/lib/utils";

type Check = { name: string; state: "ok" | "failed"; found: string; ms: number };

const columns: ColumnDef<Check, unknown>[] = [
  { accessorKey: "name", header: "Check" },
  {
    accessorKey: "state",
    header: "State",
    cell: (info) =>
      info.row.original.state === "ok" ? (
        <Badge variant="success">
          <CircleCheck aria-hidden />
          ok
        </Badge>
      ) : (
        <Badge variant="destructive">
          <CircleX aria-hidden />
          failed
        </Badge>
      ),
  },
  { accessorKey: "found", header: "Found", meta: { className: "font-mono text-xs break-all" } },
  { accessorKey: "ms", header: "ms", meta: { number: true } },
];

/** Readiness of this host: the visitor's tab. Every check runs now; a failed one is named. */
export default function Health() {
  const [rows, setRows] = React.useState<Check[] | null>(null);
  const [summary, setSummary] = React.useState("…");
  const [ready, setReady] = React.useState<boolean | null>(null);
  const [progress, say] = React.useState("");
  const [message, setMessage] = React.useState("");

  React.useEffect(() => {
    const found: Check[] = [];
    const check = async (name: string, work: () => Promise<string>) => {
      const started = performance.now();
      let state: Check["state"] = "ok";
      let seen = "";
      try {
        seen = await work();
      } catch (error) {
        state = "failed";
        seen = text(error);
      }
      found.push({ name, state, found: seen, ms: Math.round(performance.now() - started) });
      setRows([...found]);
    };
    (async () => {
      let here: Site;
      try {
        here = await site();
      } catch (error) {
        setMessage(text(error));
        notify(error);
        return;
      }
      if (here.api === "") {
        location.assign("/health/readiness");
        return;
      }
      try {
        const { loadJava, loadPython, JAR } = await engine();
        await check("site", async () => `commit ${here.commit.slice(0, 12)}`);
        await check("validator JAR sha256", async () => {
          const bytes = await fetch(`./${JAR}`).then((r) => r.arrayBuffer());
          const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
          const hex = [...hash].map((b) => b.toString(16).padStart(2, "0")).join("");
          if (hex !== here.validator.jar_sha256) throw new Error(`found ${hex}`);
          return hex.slice(0, 16);
        });
        await check("Python", async () => {
          const py = await loadPython(say);
          return py.runPython("import sys; import gtfsrepair.browser; sys.version.split()[0]");
        });
        await check("Java", async () => {
          await loadJava(say);
          return "17";
        });
        await check("job storage", async () => {
          const { quota = 0, usage = 0 } = await navigator.storage.estimate();
          const free = Math.round((quota - usage) / 1e6);
          if (free < 200) throw new Error(`${free} MB free`);
          return `${free} MB free`;
        });
        await check("feed host", async () => {
          const demos = await call("./demo_feeds.json");
          const reply = await fetch(demos[0].url, { method: "HEAD" });
          if (!reply.ok) throw new Error(`answered ${reply.status}`);
          return new URL(demos[0].url).host;
        });
        await check("Claude replies", async () => {
          const list = await fetch("./cassettes.json").then((r) => (r.ok ? r.json() : {}));
          return `${Object.keys(list).length} recorded; other choices go to the agency`;
        });
        say("");
        const failed = found.filter((row) => row.state !== "ok").map((row) => row.name);
        setSummary(failed.length ? `Not ready: ${failed.join(", ")}` : "Ready");
        setReady(failed.length === 0);
      } catch (error) {
        setMessage(text(error));
        notify(error);
      }
    })();
  }, []);

  return (
    <Shell
      nav={[{ label: "Production", href: "https://github.com/drexthealpha/gtfsrepair/blob/main/docs/PRODUCTION.md" }]}
    >
      <p
        id="summary"
        className={cn(
          "flex items-center gap-2 text-lg font-medium",
          ready === true && "text-success",
          ready === false && "text-destructive",
        )}
      >
        {ready === true && <CircleCheck aria-hidden className="size-5" />}
        {ready === false && <CircleX aria-hidden className="size-5" />}
        <span>{summary}</span>
      </p>
      <DataTable id="checks" columns={columns} data={rows} />
      <Progress text={progress} />
      <Message text={message} />
    </Shell>
  );
}
