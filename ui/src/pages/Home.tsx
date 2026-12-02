import { zodResolver } from "@hookform/resolvers/zod";
import type { ColumnDef } from "@tanstack/react-table";
import { Upload } from "lucide-react";
import * as React from "react";
import { useForm } from "react-hook-form";
import * as z from "zod/mini";

import { DataTable } from "@/components/data-table";
import { Message, Progress, Shell } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { boot, call, notify, num, site, text, type Demo, type Recorded, type Site } from "@/lib/api";
import { count, text as textColumn } from "@/lib/columns";
import { engine, tabjob } from "@/lib/runtime";

const schema = z
  .object({ url: z.string().check(z.trim()), file: z.optional(z.custom<File>((value) => value instanceof File)) })
  .check(
    // An https URL, or a .zip file.
    z.superRefine((value, ctx) => {
      if (value.file) {
        if (!/\.zip$/i.test(value.file.name))
          ctx.addIssue({ code: "custom", path: ["file"], message: "Choose a .zip file." });
        return;
      }
      if (!value.url)
        ctx.addIssue({ code: "custom", path: ["url"], message: "Paste a feed URL or choose a .zip file." });
      else if (!/^https:\/\/[^\s/]+\.[^\s]/.test(value.url) || !URL.canParse(value.url))
        ctx.addIssue({ code: "custom", path: ["url"], message: "The feed URL starts with https://." });
    }),
  );
type Feed = z.infer<typeof schema>;

type Compare = {
  name: string;
  trips_lost: number | string | null;
  cited: string;
  certificate: string;
  errors_left: number | string | null;
  dollars: string;
};
type Results = {
  headline?: { text: string; rows: Compare[]; job: { name: string; id: string } };
  scan?: { text: string; codes: { code: string; feeds: number; trips: number; repaired: number }[] };
};

const compareColumns: ColumnDef<Compare, unknown>[] = [
  textColumn("name", ""),
  { accessorFn: (row) => row.trips_lost ?? "no output", id: "trips_lost", header: "Trips lost", meta: { number: true },
    cell: (info) => { const v = info.getValue(); return typeof v === "number" ? num(v) : String(v); } },
  textColumn("cited", "Changes cited"),
  textColumn("certificate", "Certificate"),
  { accessorFn: (row) => row.errors_left ?? "no output", id: "errors_left", header: "Errors left", meta: { number: true },
    cell: (info) => { const v = info.getValue(); return typeof v === "number" ? num(v) : String(v); } },
  count("dollars", "Dollars"),
];

type Code = NonNullable<Results["scan"]>["codes"][number];
const codeColumns: ColumnDef<Code, unknown>[] = [
  textColumn("code", "Notice", "font-mono"),
  count("feeds", "Failing feeds"),
  count("trips", "Trips in them"),
  count("repaired", "Repaired to 0 errors"),
];

const jobColumns: ColumnDef<Recorded, unknown>[] = [
  {
    accessorKey: "name",
    header: "Feed",
    cell: (info) => (
      <a className="text-primary font-medium hover:underline" href={`./job.html?id=${info.row.original.id}`}>
        {info.row.original.name}
      </a>
    ),
  },
  count("before", "Errors before"),
  count("after", "Errors after"),
  {
    id: "trips",
    accessorFn: (row) => row.trips[1],
    header: "Trips kept",
    meta: { number: true },
    cell: (info) => `${num(info.row.original.trips[1])} of ${num(info.row.original.trips[0])}`,
  },
  count("changes", "Changes"),
];

export function Home({
  onTabJob,
  onServerJob,
}: {
  onTabJob: (id: string) => void;
  onServerJob: (href: string) => void;
}) {
  const [here, setHere] = React.useState<Site | null>(boot?.site ?? null);
  const [demos, setDemos] = React.useState<Demo[] | null>(boot?.demos ?? null);
  const [results, setResults] = React.useState<Results | null>(null);
  const [jobs, setJobs] = React.useState<Recorded[] | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [progress, say] = React.useState("");
  const [message, setMessage] = React.useState("");
  const fileBox = React.useRef<HTMLInputElement>(null);
  const warmed = React.useRef(false);
  const form = useForm<Feed>({ resolver: zodResolver(schema), defaultValues: { url: "" } });
  const live = here?.api === "";

  const show = React.useCallback((error: unknown) => {
    setMessage(text(error));
    notify(error);
  }, []);

  /** Loads Python and Java when the visitor shows interest, so the first verdict comes sooner. */
  const warm = React.useCallback(() => {
    if (!here || live || warmed.current) return;
    warmed.current = true;
    void engine().then((module) => module.warm());
  }, [here, live]);

  const inTab = React.useCallback(
    async (zip: Uint8Array, name: string, fault: string) => {
      const { createJob, MAX_ZIP } = await tabjob();
      if (zip.length > MAX_ZIP) throw new Error("The feed is larger than the limit in docs/LIMITS.md.");
      onTabJob(await createJob(zip, name, fault, say));
    },
    [onTabJob],
  );

  /** Downloads a feed into this tab; a feed too large for a tab goes to a runner. */
  const fetchFeed = React.useCallback(
    async (address: string, sha256: string): Promise<Uint8Array | null> => {
      say("Downloading the feed");
      const { MAX_ZIP } = await tabjob();
      let reply: Response;
      try {
        reply = await fetch(address);
      } catch {
        throw new Error("The feed URL did not return a file to this browser. Download it and choose the zip.");
      }
      if (!reply.ok) throw new Error("The feed URL did not return a file. Check the address and try again.");
      if (Number(reply.headers.get("content-length") ?? 0) > MAX_ZIP) {
        const title = encodeURIComponent(`repair: ${address}`.slice(0, 200));
        location.assign(
          `${here?.repo}/issues/new?template=repair.yml&title=${title}&feed_url=${encodeURIComponent(address)}`,
        );
        return null;
      }
      const bytes = new Uint8Array(await reply.arrayBuffer());
      if (sha256) {
        const found = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
        const hex = [...found].map((b) => b.toString(16).padStart(2, "0")).join("");
        if (hex !== sha256) throw new Error("The downloaded feed does not match its pinned sha256, so it was refused.");
      }
      return bytes;
    },
    [here],
  );

  const submit = React.useCallback(
    async ({ url, file }: Feed) => {
      setMessage("");
      setBusy(true);
      try {
        if (file) {
          if (!live) {
            await inTab(new Uint8Array(await file.arrayBuffer()), file.name, "");
            return;
          }
          const body = new FormData();
          body.append("feed", file);
          body.append("name", file.name);
          onServerJob((await call("/api/uploads", { method: "POST", body })).url);
          return;
        }
        const demo = demos?.find((item) => item.url === url);
        const fault = new URLSearchParams(location.search).get("fault") ?? "";
        if (!live) {
          const zip = await fetchFeed(url, demo?.sha256 ?? "");
          if (zip) await inTab(zip, url, fault);
          return;
        }
        const made = await call("/api/jobs", {
          method: "POST",
          headers: { "content-type": "application/json", "idempotency-key": crypto.randomUUID() },
          body: JSON.stringify({ feed_url: url, sha256: demo?.sha256 ?? "", fault }),
        });
        onServerJob(made.url);
      } catch (error) {
        show(error);
      } finally {
        say("");
        setBusy(false);
        form.setValue("file", undefined);
        if (fileBox.current) fileBox.current.value = "";
      }
    },
    [demos, live, inTab, fetchFeed, show, form, onServerJob],
  );

  const start = React.useCallback(
    (demo: Demo) => {
      // Before site.json is read, this page does not know where a job runs.
      if (!here) return;
      form.setValue("url", demo.url);
      form.setValue("file", undefined);
      void form.handleSubmit(submit)();
    },
    [form, submit, here],
  );

  React.useEffect(() => {
    void site().then(setHere, show);
    if (!boot) void call<Demo[]>("./demo_feeds.json").then(setDemos, () => setDemos([]));
    void call<Results>("./results.json").then(setResults, () => setResults({}));
    void call<Recorded[]>("./recorded/index.json").then(setJobs, () => setJobs([]));
  }, [show]);

  // A demo feed picked from the command palette on another page.
  const asked = React.useRef(false);
  React.useEffect(() => {
    if (!here || !demos || asked.current) return;
    asked.current = true;
    const query = new URLSearchParams(location.search);
    const demo = demos[Number(query.get("demo") ?? "-1")];
    if (!query.has("demo") || !demo) return;
    query.delete("demo");
    history.replaceState({}, "", `${location.pathname}${query.size ? `?${query}` : ""}`);
    start(demo);
  }, [here, demos, start]);

  const ready = Boolean(here && demos);
  return (
    <Shell
      nav={[
        { label: "Health", href: "health.html" },
        { label: "Code", href: "https://github.com/drexthealpha/gtfsrepair" },
      ]}
      onDemo={start}
    >
      <h1 className="max-w-3xl text-2xl font-semibold tracking-tight text-balance sm:text-3xl">
        Paste a transit feed. Get its errors repaired, every trip kept, every change cited.
      </h1>
      <Form {...form}>
        <form
          id="form"
          className="grid grid-cols-1 gap-3"
          noValidate
          onSubmit={form.handleSubmit(submit)}
          onPointerEnter={warm}
          onFocus={warm}
        >
          <FormField
            control={form.control}
            name="url"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="sr-only" htmlFor="url">
                  Feed URL
                </FormLabel>
                <div className="flex gap-2">
                  <FormControl id="url">
                    <Input type="url" placeholder="https://…/gtfs.zip" autoComplete="url" className="h-10" {...field} />
                  </FormControl>
                  <Button
                    type="submit"
                    id="go"
                    size="lg"
                    disabled={!ready || busy}
                    onClick={() => form.setValue("file", undefined)}
                  >
                    Repair
                  </Button>
                </div>
                <FormMessage />
              </FormItem>
            )}
          />
          <div className="flex flex-wrap items-center gap-2" id="demos">
            {demos === null || here === null
              ? [0, 1, 2].map((at) => <Skeleton key={at} className="h-8 w-40" />)
              : demos.map((demo) => (
                  <Button
                    key={demo.url}
                    type="button"
                    variant="secondary"
                    size="sm"
                    disabled={busy}
                    onPointerEnter={warm}
                    onClick={() => start(demo)}
                  >
                    {demo.name}
                  </Button>
                ))}
          </div>
          <FormField
            control={form.control}
            name="file"
            render={() => (
              <FormItem id="upload-row" hidden={!ready}>
                <FormLabel className="text-muted-foreground w-fit cursor-pointer font-normal" htmlFor="file">
                  <Upload className="size-4" aria-hidden />
                  <span>Or choose a feed zip</span>
                </FormLabel>
                <FormControl id="file">
                  <Input
                    ref={fileBox}
                    type="file"
                    accept=".zip"
                    aria-label="Feed zip"
                    className="max-w-sm"
                    disabled={busy}
                    onChange={(event) => {
                      const picked = event.target.files?.[0];
                      if (!picked) return;
                      form.setValue("file", picked);
                      void form.handleSubmit(submit)();
                    }}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        </form>
      </Form>
      <Progress text={progress} />
      <Message text={message} />

      {results?.headline && (
        <section id="headline" className="grid grid-cols-1 gap-3">
          <p className="text-lg font-medium" id="headline-text">
            {results.headline.text}
          </p>
          <DataTable id="compare" columns={compareColumns} data={results.headline.rows} />
          <div id="headline-links">
            <Button asChild variant="outline">
              <a href={`job.html?id=${results.headline.job.id}`}>{results.headline.job.name}</a>
            </Button>
          </div>
        </section>
      )}
      {results?.scan && (
        <section id="scan" className="grid grid-cols-1 gap-3">
          <p className="text-lg font-medium" id="scan-text">
            {results.scan.text}
          </p>
          <DataTable id="codes" columns={codeColumns} data={results.scan.codes} search="Find a notice" />
        </section>
      )}
      {results === null && <Skeleton className="h-40 w-full" />}
      {(jobs === null || jobs.length > 0) && (
        <section id="recorded" className="grid grid-cols-1 gap-3">
          <h2 className="text-lg font-semibold">Recorded jobs</h2>
          <DataTable id="jobs" columns={jobColumns} data={jobs} />
        </section>
      )}
    </Shell>
  );
}
