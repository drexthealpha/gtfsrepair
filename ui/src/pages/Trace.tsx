import type { ColumnDef } from "@tanstack/react-table";
import { RotateCcw } from "lucide-react";
import * as React from "react";

import { DataTable, stop } from "@/components/data-table";
import { Message, Shell } from "@/components/shell";
import { Button } from "@/components/ui/button";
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
import { call, jobHref, notify, num, root, text, which } from "@/lib/api";
import { tabjob } from "@/lib/runtime";

type Node = {
  checkpoint_id?: number;
  round: number;
  node: string;
  ms: number;
  model: string;
  tokens: number;
  dollars: number;
  request_id: string;
  inputs_sha256: string;
  output_sha256: string;
  runs?: number;
  at: string;
};
type TraceData = { status: string; place: string; nodes: Node[] };

export default function Trace() {
  const [job] = React.useState(which);
  const [trace, setTrace] = React.useState<TraceData | null>(null);
  const [summary, setSummary] = React.useState("");
  const [message, setMessage] = React.useState("");
  const [replayFrom, setReplayFrom] = React.useState<Node | null>(null);
  const [picked, setPicked] = React.useState<Node | null>(null);
  const [busy, setBusy] = React.useState(false);

  const show = React.useCallback((error: unknown) => {
    setMessage(text(error));
    notify(error);
  }, []);

  const draw = React.useCallback((data: TraceData) => {
    const ms = data.nodes.reduce((a, n) => a + n.ms, 0);
    const dollars = data.nodes.reduce((a, n) => a + n.dollars, 0);
    setSummary(
      `${num(data.nodes.length)} steps · ${(ms / 1000).toFixed(1)} s · $${dollars.toFixed(4)} · ${data.place} · ${data.status}`,
    );
    setTrace(data);
  }, []);

  React.useEffect(() => {
    let timer = 0;
    (async () => {
      try {
        if (job.kind === "recorded") {
          draw((await call(`${root}recorded/${job.id}/job.json`)).trace);
        } else if (job.kind === "tab") {
          const { readJob } = await tabjob();
          draw((await readJob(job.id, setSummary)).trace);
        } else {
          const again = async () => {
            const data = await call<TraceData>(`/api/jobs/${job.id}/trace`);
            draw(data);
            if (data.status === "running" || data.status === "queued") timer = window.setTimeout(() => void again().catch(show), 1000);
          };
          await again();
        }
      } catch (error) {
        show(error);
      }
    })();
    return () => window.clearTimeout(timer);
  }, [job, draw, show]);

  const replay = async (n: Node) => {
    setBusy(true);
    try {
      if (job.kind === "tab") {
        const fresh = await (await tabjob()).replayJob(job.id, n.checkpoint_id ?? 0, setSummary);
        location.href = `job.html?run=${fresh}`;
      } else {
        const made = await call(`/api/jobs/${job.id}/replay?checkpoint=${n.checkpoint_id}`, { method: "POST" });
        location.href = made.url;
      }
    } catch (error) {
      setReplayFrom(null);
      show(error);
    } finally {
      setBusy(false);
    }
  };

  const canReplay = Boolean(trace && ["done", "failed", "killed"].includes(trace.status) && job.kind !== "recorded");
  const columns = React.useMemo<ColumnDef<Node, unknown>[]>(
    () => [
      { accessorFn: (n) => n.checkpoint_id ?? "", id: "checkpoint", header: "Checkpoint", meta: { number: true } },
      { accessorKey: "round", header: "Round", meta: { number: true } },
      { accessorKey: "node", header: "Step", meta: { className: "font-mono text-xs" } },
      { accessorKey: "ms", header: "ms", meta: { number: true }, cell: (info) => num(info.row.original.ms) },
      { accessorKey: "model", header: "Model", meta: { className: "text-xs" } },
      { accessorFn: (n) => n.tokens || "", id: "tokens", header: "Tokens", meta: { number: true } },
      { accessorFn: (n) => (n.dollars ? n.dollars.toFixed(5) : ""), id: "dollars", header: "Dollars", meta: { number: true } },
      { accessorKey: "request_id", header: "Request", meta: { className: "font-mono text-xs" } },
      { accessorFn: (n) => n.inputs_sha256.slice(0, 12), id: "input", header: "Input", meta: { className: "font-mono text-xs" } },
      { accessorFn: (n) => n.output_sha256.slice(0, 12), id: "output", header: "Output", meta: { className: "font-mono text-xs" } },
      { accessorFn: (n) => n.runs ?? "", id: "runs", header: "Runs", meta: { number: true } },
      { accessorKey: "at", header: "Finished", meta: { className: "text-xs whitespace-nowrap" } },
      {
        id: "replay",
        header: "",
        enableSorting: false,
        cell: (info) =>
          canReplay ? (
            <Button
              size="sm"
              variant="outline"
              onClick={(event) => {
                stop(event);
                setReplayFrom(info.row.original);
              }}
            >
              <RotateCcw />
              Replay from here
            </Button>
          ) : null,
      },
    ],
    [canReplay],
  );

  return (
    <Shell nav={[{ label: "Job", href: jobHref(job), id: "job-link" }]} jumps={[{ label: "Job", href: jobHref(job) }]}>
      <p className="text-lg font-medium" id="summary">
        {summary || <Skeleton className="h-6 w-80" />}
      </p>
      <DataTable id="nodes" columns={columns} data={trace?.nodes ?? (message ? [] : null)} onRowClick={setPicked} />
      <Message text={message} />

      <Dialog open={replayFrom !== null} onOpenChange={(open) => !open && !busy && setReplayFrom(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Replay from {replayFrom?.node}?</DialogTitle>
            <DialogDescription>
              A new job keeps every checkpoint up to this one and runs the steps after it.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline" disabled={busy}>
                Cancel
              </Button>
            </DialogClose>
            <Button disabled={busy} onClick={() => replayFrom && void replay(replayFrom)}>
              Start replay
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Sheet open={picked !== null} onOpenChange={(open) => !open && setPicked(null)}>
        <SheetContent>
          {picked && (
            <>
              <SheetHeader>
                <SheetTitle className="font-mono">{picked.node}</SheetTitle>
                <SheetDescription>
                  Checkpoint {picked.checkpoint_id ?? "none"} · round {picked.round}
                </SheetDescription>
              </SheetHeader>
              <dl className="grid grid-cols-1 gap-x-4 gap-y-2 px-4 pb-6 text-sm sm:grid-cols-[auto_1fr]">
                {Object.entries(picked).map(([key, value]) => (
                  <React.Fragment key={key}>
                    <dt className="text-muted-foreground">{key.replace(/_/g, " ")}</dt>
                    <dd className="font-mono text-xs break-all sm:leading-5">{String(value)}</dd>
                  </React.Fragment>
                ))}
              </dl>
            </>
          )}
        </SheetContent>
      </Sheet>
    </Shell>
  );
}
