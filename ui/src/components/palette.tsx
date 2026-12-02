import { Activity, FileText, Home, ListTree, Monitor, Moon, PlayCircle, Sun } from "lucide-react";
import * as React from "react";

import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
} from "@/components/ui/command";
import { call, root, type Demo, type Recorded } from "@/lib/api";
import { useTheme } from "@/lib/theme";

export type Jump = { label: string; href: string };

/** Ctrl K or Cmd K: demo feeds, recorded jobs, pages, theme. */
export default function Palette({
  open,
  setOpen,
  pages,
  onDemo,
}: {
  open: boolean;
  setOpen: (open: boolean) => void;
  pages: Jump[];
  onDemo?: (demo: Demo) => void;
}) {
  const { setTheme } = useTheme();
  const [demos, setDemos] = React.useState<Demo[]>([]);
  const [jobs, setJobs] = React.useState<Recorded[]>([]);
  React.useEffect(() => {
    if (!open || demos.length) return;
    void call<Demo[]>(`${root}demo_feeds.json`).then(setDemos, () => {});
    void call<Recorded[]>(`${root}recorded/index.json`).then(setJobs, () => {});
  }, [open, demos.length]);
  const run = (work: () => void) => () => {
    setOpen(false);
    work();
  };
  const go = (href: string) => run(() => location.assign(href));
  return (
    <CommandDialog open={open} onOpenChange={setOpen} title="Jump to" description="Demo feeds, recorded jobs, pages and theme">
      <CommandInput placeholder="Jump to" />
      <CommandList>
        <CommandEmpty>Nothing found</CommandEmpty>
        {demos.length > 0 && (
          <CommandGroup heading="Demo feeds">
            {demos.map((demo, at) => (
              <CommandItem
                key={demo.url}
                value={`demo ${demo.name}`}
                onSelect={run(() => (onDemo ? onDemo(demo) : location.assign(`${root}?demo=${at}`)))}
              >
                <PlayCircle />
                {demo.name}
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        {jobs.length > 0 && (
          <CommandGroup heading="Recorded jobs">
            {jobs.map((job) => (
              <CommandItem key={job.id} value={`job ${job.name}`} onSelect={go(`${root}job.html?id=${job.id}`)}>
                <FileText />
                {job.name}
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        <CommandSeparator />
        <CommandGroup heading="Pages">
          <CommandItem value="page home" onSelect={go(root)}>
            <Home />
            Home
          </CommandItem>
          <CommandItem value="page health" onSelect={go(`${root}health.html`)}>
            <Activity />
            Health
          </CommandItem>
          {pages.map((page) => (
            <CommandItem key={page.href} value={`page ${page.label}`} onSelect={go(page.href)}>
              <ListTree />
              {page.label}
            </CommandItem>
          ))}
        </CommandGroup>
        <CommandSeparator />
        <CommandGroup heading="Theme">
          <CommandItem value="theme light" onSelect={run(() => setTheme("light"))}>
            <Sun />
            Light
          </CommandItem>
          <CommandItem value="theme dark" onSelect={run(() => setTheme("dark"))}>
            <Moon />
            Dark
          </CommandItem>
          <CommandItem value="theme system" onSelect={run(() => setTheme("system"))}>
            <Monitor />
            Same as the system
          </CommandItem>
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
