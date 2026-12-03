import type { ColumnDef } from "@tanstack/react-table";
import { ArrowRight, Download, ShieldCheck } from "lucide-react";
import * as React from "react";
import { toast } from "sonner";

import { DataTable, stop, TableSkeleton } from "@/components/data-table";
import { Message, Progress, Shell } from "@/components/shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { call, notify, num, root, text, total, traceHref, which } from "@/lib/api";
import { count, text as textColumn } from "@/lib/columns";
import { engine, tabjob, verify } from "@/lib/runtime";
import { cn } from "@/lib/utils";

const ErrorsChart = React.lazy(() => import("@/components/errors-chart"));

const FILES = ["output.zip", "changes.json", "certificate.json", "agency_decisions.json"];
const PAGE = 50;
/** How often the job is asked for its state, in ms. */
const POLL = 200;
const HOLD = 8;

type Result = {
  errors_before: Record<string, number>;
  errors_after: Record<string, number>;
  trips: [number, number];
  changes: number;
  verdict?: string;
  error?: { message: string } | null;
  explanations?: unknown;
};
type JobRecord = {
  job_id: string;
  status: string;
  request?: { feed_url?: string; name?: string };
  result?: Result | null;
};
type LogItem = { seq: number; node: string; text: string };
type Change = {
  change_id: string;
  file: string;
  csv_row_number?: number | null;
  field: string;
  old_value?: string;
  new_value?: string;
  notice_code: string;
  notice_url: string;
  gtfs_reference_url: string;
  rule_quote: string;
  method: string;
  candidates?: { label: string; value?: string; evidence?: string }[];
  evidence?: string;
  explanation?: string;
  model?: string;
};
type Decision = { file: string; field: string; value: string; reason: string; options: string[] };
type Delivered = { name: string; href: string; download?: string };
type Certificate = Record<string, unknown>;

const place = (item: Change) =>
  item.csv_row_number ? `${item.file} row ${item.csv_row_number}` : `${item.file} new row`;
const chosen = (item: Change) =>
  item.method === "claude_choice"
    ? `chosen by ${item.model} from: ${(item.candidates ?? []).map((c) => c.label).join(" / ")}`
    : "";
const newValue = (item: Change) => item.new_value || (item.field === "*" ? "removed" : "empty");

function Values({ item }: { item: Change }) {
  return (
    <span className="font-mono text-xs break-all">
      {item.old_value && <del className="text-destructive">{item.old_value}</del>}
      {" → "}
      <ins className="text-success no-underline">{newValue(item)}</ins>
    </span>
  );
}

const external = "text-primary hover:underline";

const changeColumns: ColumnDef<Change, unknown>[] = [
  {
    id: "place",
    accessorFn: place,
    header: "Place",
    cell: (info) => {
      const item = info.row.original;
      return (
        <div className="grid grid-cols-1 gap-0.5">
          <b className="font-medium whitespace-nowrap">{place(item)}</b>
          {chosen(item) && <span className="text-muted-foreground text-xs">{chosen(item)}</span>}
        </div>
      );
    },
  },
  {
    accessorKey: "field",
    header: "Field",
    cell: (info) => (info.row.original.field === "*" ? "" : <span className="font-mono text-xs">{info.row.original.field}</span>),
  },
  { id: "values", accessorFn: (row) => `${row.old_value ?? ""} ${newValue(row)}`, header: "Change", cell: (info) => <Values item={info.row.original} /> },
  {
    id: "rule",
    accessorFn: (row) => `${row.notice_code} ${row.rule_quote}`,
    header: "Rule",
    cell: (info) => {
      const item = info.row.original;
      return (
        <div className="grid max-w-sm gap-1">
          <q className="text-muted-foreground line-clamp-2 text-xs">{item.rule_quote}</q>
          <span className="text-xs">
            <a className={external} href={item.gtfs_reference_url} onClick={stop}>
              rule
            </a>
            {" · "}
            <a className={cn(external, "font-mono")} href={item.notice_url} onClick={stop}>
              {item.notice_code}
            </a>
          </span>
        </div>
      );
    },
  },
];

const decisionColumns: ColumnDef<Decision, unknown>[] = [
  textColumn("file", "File"),
  textColumn("field", "Field", "font-mono text-xs"),
  textColumn("value", "Value", "font-mono text-xs"),
  textColumn("reason", "Why"),
  { id: "options", accessorFn: (row) => row.options.join(" / "), header: "Options" },
];

type Code = { code: string; before: number; after: number };
const codeColumns: ColumnDef<Code, unknown>[] = [
  textColumn("code", "Notice", "font-mono text-xs"),
  count("before", "Before"),
  count("after", "After"),
];

export default function Job() {
  const [job] = React.useState(which);
  const api = `/api/jobs/${job.id}`;
  const [rec, setRec] = React.useState<JobRecord | null>(null);
  const [events, setEvents] = React.useState<LogItem[]>([]);
  const [firstBefore, setFirstBefore] = React.useState<string | null>(null);
  const [found, setFound] = React.useState<string | null>(null);
  const [changes, setChanges] = React.useState<Change[] | null>(null);
  const [changeCount, setChangeCount] = React.useState(0);
  const [more, setMore] = React.useState(false);
  const [decisions, setDecisions] = React.useState<Decision[] | null>(null);
  const [files, setFiles] = React.useState<Delivered[] | null>(null);
  const [certificate, setCertificate] = React.useState<Certificate | null>(null);
  const [progress, say] = React.useState("");
  const [message, setMessage] = React.useState("");
  const [tabResume, setTabResume] = React.useState(false);
  const [confirmKill, setConfirmKill] = React.useState(false);
  const [verifying, setVerifying] = React.useState(false);
  const [verifyOpen, setVerifyOpen] = React.useState(false);
  const [verifyOutput, setVerifyOutput] = React.useState("");
  const [picked, setPicked] = React.useState<Change | null>(null);
  const [wrong, setWrong] = React.useState<Record<string, string>>({});
  const [tab, setTab] = React.useState("changes");
  const ctl = React.useRef({
    more: async () => {},
    kick: () => {},
    resumeTab: async () => {},
    bytesOf: async (name: string): Promise<Uint8Array> => {
      throw new Error(name);
    },
  });
  const lastError = React.useRef("");

  const show = React.useCallback((error: unknown) => {
    const said = text(error);
    setMessage(said);
    if (said !== lastError.current) notify(error);
    lastError.current = said;
  }, []);

  React.useEffect(() => {
    let seen = 0;
    let shown = 0;
    let held: Change[] = [];
    let status = "";
    let loaded = false;
    let filesAsked = false;
    let polling = false;
    let timer = 0;
    let delivered = false;
    let allChanges = 0;

    const log = (items: LogItem[]) => {
      const fresh = items.filter((item) => item.seq > seen);
      for (const item of fresh) {
        const first = item.node === "validate" ? item.text.match(/^([\d,]+) errors/) : null;
        if (first?.[1]) setFirstBefore((had) => had ?? first[1] ?? null);
        if (item.node === "found") setFound((had) => had ?? item.text);
        if (item.node === "deliver") delivered = true;
        seen = item.seq;
      }
      if (fresh.length) setEvents((had) => [...had, ...fresh]);
    };

    const deliver = async () => {
      if (filesAsked) return;
      filesAsked = true;
      const found: Delivered[] = [];
      for (const name of FILES) {
        if (job.kind === "tab") {
          const { readFile } = await tabjob();
          const bytes = await readFile(job.id, name);
          found.push({ name, href: URL.createObjectURL(new Blob([new Uint8Array(bytes)])), download: `${job.id}-${name}` });
          continue;
        }
        const href = job.kind === "recorded" ? `${root}recorded/${job.id}/${name}` : `${api}/files/${name}`;
        if (job.kind === "recorded") {
          const there = await fetch(href, { method: "HEAD" });
          if (!there.ok) continue;
        }
        found.push({ name, href });
      }
      setFiles(found);
      const sealed = found.find((item) => item.name === "certificate.json");
      if (sealed) {
        const body = await fetch(sealed.href).then((r) => (r.ok ? r.json() : null), () => null);
        setCertificate(body);
      }
    };

    const draw = (data: JobRecord) => {
      setRec(data);
      const result = data.result;
      if (result?.error) show(new Error(result.error.message));
      if (status && status !== data.status && job.kind !== "recorded") {
        if (data.status === "done" && result) {
          toast.success("Job done", {
            description: `${num(total(result.errors_before))} errors before, ${num(total(result.errors_after))} after`,
          });
        } else if (data.status === "failed") toast.error("Job failed");
        else if (data.status === "killed") toast("Worker killed");
      }
      status = data.status;
      if (data.status === "done") void deliver().catch(show);
    };

    const loadChanges = async (all: number) => {
      const page: Change[] =
        job.kind === "server" ? (await call(`${api}/changes?start=${shown}`)).changes : held.slice(shown, shown + PAGE);
      setChangeCount(all);
      setChanges((had) => [...(had ?? []), ...page]);
      shown += page.length;
      const last = job.kind === "server" ? all : held.length;
      setMore(!(page.length === 0 || shown >= last));
    };
    ctl.current.more = () => loadChanges(allChanges).catch(show);

    // Until the verdict, the server holds each request for lines until a new one is written.
    const poll = async () => {
      try {
        log(await call(`${api}/events?after=${seen}&wait=${delivered ? 0 : HOLD}`));
        const data = await call<JobRecord>(api);
        draw(data);
        if (data.status === "done" && data.result) {
          if (!loaded) {
            loaded = true;
            allChanges = data.result.changes;
            await loadChanges(data.result.changes);
            const asked = await fetch(`${api}/files/agency_decisions.json`);
            setDecisions(await asked.json());
          }
          if (data.result.explanations) return false;
        }
        if (data.status === "failed") return false;
      } catch (error) {
        show(error);
        return false;
      }
      return true;
    };
    const loop = async () => {
      if (await poll()) timer = window.setTimeout(loop, delivered ? POLL : 0);
      else polling = false;
    };
    ctl.current.kick = () => {
      if (polling) return;
      polling = true;
      timer = window.setTimeout(loop, POLL);
    };

    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const drawTab = (page: any) => {
      log(page.events);
      draw(page.job);
      if (page.job.status === "killed") setTabResume(true);
      if (page.want !== "done" && page.job.status !== "done") return;
      say("");
      held = page.changes ?? [];
      allChanges = page.job.result.changes;
      if (shown === 0 && !loaded) {
        loaded = true;
        void loadChanges(page.job.result.changes);
      }
      setDecisions(page.decisions ?? []);
    };

    const inTab = async () => {
      const { readJob, runJob } = await tabjob();
      const { loadJava } = await engine();
      void loadJava(() => {}).catch(() => {});
      const start = async () => {
        setTabResume(false);
        await runJob(job.id, say, drawTab).catch((error: unknown) => {
          say("");
          show(error);
        });
      };
      ctl.current.resumeTab = start;
      const page = await readJob(job.id, say);
      const fresh = page.trace.nodes.length === 0;
      drawTab(page);
      say("");
      if (page.job.status === "done" || page.job.status === "failed") return;
      if (fresh) {
        await start();
        return;
      }
      setTabResume(true);
      const kept = page.trace.nodes.length;
      setEvents((had) => [...had, { seq: -1, node: "", text: `Worker killed. ${kept} finished steps are kept.` }]);
    };

    ctl.current.bytesOf = async (name: string) => {
      if (job.kind === "tab") return (await tabjob()).readFile(job.id, name);
      const reply = await fetch(`${root}recorded/${job.id}/${name}`);
      if (!reply.ok) throw new Error(`This feed is too large for a browser. Run: python tools/verify_certificate.py`);
      return new Uint8Array(await reply.arrayBuffer());
    };

    (async () => {
      try {
        if (job.kind === "recorded") {
          const data = await call(`${root}recorded/${job.id}/job.json`);
          held = data.changes;
          log(data.events);
          draw(data.job);
          allChanges = data.job.result.changes;
          await loadChanges(data.job.result.changes);
          setDecisions(data.decisions);
        } else if (job.kind === "tab") {
          await inTab();
        } else {
          polling = true;
          await loop();
        }
      } catch (error) {
        say("");
        show(error);
      }
    })();
    return () => window.clearTimeout(timer);
  }, [api, job, show]);

  const action = async (name: "kill" | "resume") => {
    setMessage("");
    if (job.kind === "tab") {
      if (name === "kill") location.reload();
      else await ctl.current.resumeTab();
      return;
    }
    await call(`${api}/${name}`, { method: "POST" }).catch(show);
    ctl.current.kick();
  };

  const runVerify = async () => {
    setMessage("");
    setVerifying(true);
    setVerifyOpen(true);
    setVerifyOutput("");
    try {
      if (job.kind === "server") {
        const done = await call(`${api}/verify`, { method: "POST" });
        setVerifyOutput(`${done.output}${done.seconds} s`);
      } else {
        const { verifyInBrowser } = await verify();
        setVerifyOutput(await verifyInBrowser(ctl.current.bytesOf, say));
      }
    } catch (error) {
      setVerifyOpen(false);
      show(error);
    } finally {
      say("");
      setVerifying(false);
    }
  };

  const markWrong = async (item: Change) => {
    try {
      if (job.kind === "server") await call(`${api}/feedback/${item.change_id}`, { method: "POST" });
      else await (await tabjob()).feedback(job.id, item.change_id);
      setWrong((had) => ({ ...had, [item.change_id]: job.kind === "server" ? "Logged" : "Logged in this browser" }));
    } catch (error) {
      show(error);
    }
  };

  const result = rec?.result ?? null;
  const done = rec?.status === "done" && result;
  const running = rec?.status === "running" || rec?.status === "queued";
  const killVisible = running && job.kind !== "recorded" && !tabResume;
  const resumeVisible =
    job.kind === "server" ? ["killed", "failed"].includes(rec?.status ?? "") : job.kind === "tab" && tabResume;
  const before = done ? num(total(result.errors_before)) : (firstBefore ?? "…");
  const after = done ? num(total(result.errors_after)) : "…";
  const codes: Code[] = done
    ? [...new Set([...Object.keys(result.errors_before), ...Object.keys(result.errors_after)])].map((code) => ({
        code,
        before: result.errors_before[code] ?? 0,
        after: result.errors_after[code] ?? 0,
      }))
    : [];
  const passed = /\bPASS\b/.test(verifyOutput);

  return (
    <Shell
      nav={[{ label: "Trace", href: traceHref(job), id: "trace-link" }]}
      jumps={[{ label: "Trace of this job", href: traceHref(job) }]}
    >
      <p id="source" className="text-muted-foreground font-mono text-sm break-all">
        {rec ? rec.request?.feed_url || rec.request?.name || rec.job_id : <Skeleton className="h-5 w-2/3" />}
      </p>
      <div id="verdict" aria-live="polite" className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 sm:max-w-xl">
        <Card className="py-3">
          <CardContent className="grid grid-cols-1 gap-0.5">
            <b id="before" className="text-destructive text-3xl font-semibold tabular-nums sm:text-4xl">
              {before}
            </b>
            <span className="text-muted-foreground text-sm">errors before</span>
          </CardContent>
        </Card>
        <ArrowRight aria-hidden className="text-muted-foreground size-6" />
        <Card className="py-3">
          <CardContent className="grid grid-cols-1 gap-0.5">
            <b
              id="after"
              className={cn("text-3xl font-semibold tabular-nums sm:text-4xl", after === "0" && "text-success")}
            >
              {after}
            </b>
            <span className="text-muted-foreground text-sm">errors after</span>
          </CardContent>
        </Card>
      </div>
      {found && (
        <p id="found" className="text-muted-foreground font-mono text-sm">
          {found}
        </p>
      )}
      <p className="text-lg font-medium" id="trips">
        {done && `${num(result.trips[1])} of ${num(result.trips[0])} trips kept · ${num(result.changes)} changes`}
      </p>
      {(killVisible || resumeVisible) && (
        <div className="flex flex-wrap gap-2">
          {killVisible && (
            <Button id="kill" variant="outline" onClick={() => setConfirmKill(true)}>
              Kill worker
            </Button>
          )}
          {resumeVisible && (
            <Button id="resume" onClick={() => void action("resume")}>
              Resume
            </Button>
          )}
        </div>
      )}
      <Message text={message} />
      <Progress text={progress} />

      {rec === null ? (
        <div className="grid grid-cols-1 gap-3" aria-hidden>
          <Skeleton className="h-9 w-80" />
          <TableSkeleton columns={4} rows={5} />
        </div>
      ) : (
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="changes">
              Changes {changes !== null && <Badge variant="secondary">{num(changeCount)}</Badge>}
            </TabsTrigger>
            <TabsTrigger value="decisions">
              Decisions {decisions !== null && <Badge variant="secondary">{num(decisions.length)}</Badge>}
            </TabsTrigger>
            <TabsTrigger value="codes">Codes</TabsTrigger>
            <TabsTrigger value="log">
              Log <Badge variant="secondary">{num(events.length)}</Badge>
            </TabsTrigger>
            <TabsTrigger value="certificate">Certificate</TabsTrigger>
          </TabsList>

          <TabsContent value="changes" forceMount className="grid grid-cols-1 gap-3 pt-2" id="changes-section">
            <h2 id="changes-title" className="font-semibold" hidden={changes === null}>
              {num(changeCount)} changes
            </h2>
            <div id="changes">
              <DataTable
                columns={changeColumns}
                data={changes ?? (done || running ? null : [])}
                rowClassName="change"
                search="Find a change"
                onRowClick={setPicked}
              />
            </div>
            {more && (
              <Button id="more" variant="outline" className="w-fit" onClick={() => void ctl.current.more()}>
                More
              </Button>
            )}
          </TabsContent>

          <TabsContent value="decisions" forceMount className="grid grid-cols-1 gap-3 pt-2" id="decisions-section">
            <h2 id="decisions-title" className="font-semibold">
              {decisions !== null && `${num(decisions.length)} for the agency to decide`}
            </h2>
            <DataTable
              id="decisions"
              columns={decisionColumns}
              data={decisions ?? (done ? null : [])}
              pageSize={50}
              search="Find a decision"
            />
          </TabsContent>

          <TabsContent value="codes" forceMount className="grid grid-cols-1 gap-4 pt-2" id="codes-section">
            {done && codes.length > 0 && (
              <React.Suspense fallback={<Skeleton className="h-48 w-full" />}>
                {tab === "codes" && <ErrorsChart rows={codes} />}
              </React.Suspense>
            )}
            <DataTable id="codes" columns={codeColumns} data={done ? codes : running ? null : []} search="Find a notice" />
          </TabsContent>

          <TabsContent value="log" forceMount className="pt-2">
            <ul id="log" className="divide-y rounded-md border text-sm">
              {events.map((item, at) => (
                <li key={`${item.seq}-${at}`} className="flex gap-3 px-3 py-1.5">
                  {item.node && <span className="text-muted-foreground w-44 shrink-0 font-mono text-xs leading-5 break-all">{item.node}</span>}
                  <span>{item.text}</span>
                </li>
              ))}
            </ul>
          </TabsContent>

          <TabsContent value="certificate" forceMount className="grid grid-cols-1 gap-4 pt-2">
            <div className="flex flex-wrap items-center gap-2">
              {done && (
                <Button id="verify" onClick={() => void runVerify()} disabled={verifying}>
                  <ShieldCheck />
                  Verify this certificate
                </Button>
              )}
              <span id="files" className="flex flex-wrap gap-2">
                {files?.map((item) => (
                  <Button key={item.name} asChild variant="outline" size="sm">
                    <a href={item.href} download={item.download}>
                      <Download aria-hidden />
                      {item.name}
                    </a>
                  </Button>
                ))}
              </span>
            </div>
            {done && files === null && <Skeleton className="h-24 w-full" />}
            {certificate && <CertificateFacts body={certificate} />}
          </TabsContent>
        </Tabs>
      )}

      <Dialog open={confirmKill} onOpenChange={setConfirmKill}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Kill the worker?</DialogTitle>
            <DialogDescription>Finished steps are kept. Resume runs only the steps that are left.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline">Cancel</Button>
            </DialogClose>
            <Button
              variant="destructive"
              onClick={() => {
                setConfirmKill(false);
                void action("kill");
              }}
            >
              Kill
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={verifyOpen} onOpenChange={(open) => !verifying && setVerifyOpen(open)}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              Certificate verification
              {!verifying && verifyOutput && (
                <Badge variant={passed ? "success" : "destructive"}>{passed ? "PASS" : "FAIL"}</Badge>
              )}
            </DialogTitle>
            <DialogDescription>Every change replayed on the input, then the validator run on the output.</DialogDescription>
          </DialogHeader>
          {verifying && !verifyOutput && (
            <div className="grid grid-cols-1 gap-2" aria-hidden>
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          )}
          {verifying && <Progress text={progress || "Verifying"} />}
          <pre
            id="verify-output"
            hidden={!verifyOutput}
            className={cn(
              "bg-muted max-h-96 overflow-auto rounded-md p-3 font-mono text-xs whitespace-pre-wrap",
              passed ? "text-success" : "text-destructive",
            )}
          >
            {verifyOutput}
          </pre>
        </DialogContent>
      </Dialog>

      <Sheet open={picked !== null} onOpenChange={(open) => !open && setPicked(null)}>
        <SheetContent>
          {picked && (
            <>
              <SheetHeader>
                <SheetTitle>{place(picked)}</SheetTitle>
                <SheetDescription className="font-mono">{picked.field === "*" ? "whole row" : picked.field}</SheetDescription>
              </SheetHeader>
              <div className="grid grid-cols-1 gap-4 px-4 pb-6 text-sm">
                <Values item={picked} />
                <p>{picked.explanation || picked.evidence}</p>
                {picked.explanation && picked.evidence && (
                  <p className="text-muted-foreground">{picked.evidence}</p>
                )}
                <blockquote className="border-l-2 pl-3 italic">{picked.rule_quote}</blockquote>
                <p className="flex gap-3">
                  <a className={external} href={picked.gtfs_reference_url}>
                    rule
                  </a>
                  <a className={cn(external, "font-mono")} href={picked.notice_url}>
                    {picked.notice_code}
                  </a>
                </p>
                {picked.method === "claude_choice" && (
                  <div className="grid grid-cols-1 gap-1">
                    <span className="text-muted-foreground">chosen by {picked.model} from</span>
                    <ul className="grid grid-cols-1 gap-1">
                      {(picked.candidates ?? []).map((candidate) => (
                        <li key={candidate.label} className="bg-muted rounded px-2 py-1 font-mono text-xs">
                          {candidate.label}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {job.kind !== "recorded" && (
                  <Button
                    variant="outline"
                    className="w-fit"
                    disabled={Boolean(wrong[picked.change_id])}
                    onClick={() => void markWrong(picked)}
                  >
                    {wrong[picked.change_id] ?? "Wrong fix"}
                  </Button>
                )}
              </div>
            </>
          )}
        </SheetContent>
      </Sheet>
    </Shell>
  );
}

function CertificateFacts({ body }: { body: Certificate }) {
  const facts = Object.entries(body).filter(([, value]) => typeof value !== "object" || value === null);
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-1 rounded-md border p-3 text-sm sm:grid-cols-[auto_1fr]">
      {facts.map(([key, value]) => (
        <React.Fragment key={key}>
          <dt className="text-muted-foreground">{key.replace(/_/g, " ")}</dt>
          <dd className="font-mono text-xs break-all sm:leading-5">{String(value)}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}
