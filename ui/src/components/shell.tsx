import { Moon, Search, Sun } from "lucide-react";
import * as React from "react";

import type { Jump } from "@/components/palette";
import { Button } from "@/components/ui/button";
import { Toaster } from "@/components/ui/sonner";
import { root, site, type Demo, type Site } from "@/lib/api";
import { useTheme } from "@/lib/theme";

// The command palette is loaded the first time it is opened, so the first screen stays small.
const Palette = React.lazy(() => import("@/components/palette"));

const link = "text-muted-foreground hover:text-foreground text-sm underline-offset-4 hover:underline";

export function Shell({
  nav,
  jumps = [],
  onDemo,
  children,
}: {
  nav: (Jump & { id?: string; external?: boolean })[];
  jumps?: Jump[];
  onDemo?: (demo: Demo) => void;
  children: React.ReactNode;
}) {
  const [open, setOpen] = React.useState(false);
  const [used, setUsed] = React.useState(false);
  const { resolved, setTheme } = useTheme();
  React.useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        setUsed(true);
        setOpen((was) => !was);
      }
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);
  return (
    <div className="flex min-h-svh flex-col">
      <header className="mx-auto flex w-full max-w-5xl items-center gap-3 px-4 py-3 sm:px-6">
        <a href={root} id="home" className="font-semibold tracking-tight">
          gtfsrepair
        </a>
        <nav className="ml-auto flex items-center gap-3">
          {nav.map((item) => (
            <a key={item.label} id={item.id} href={item.href} className={link}>
              {item.label}
            </a>
          ))}
          <Button
            variant="outline"
            size="sm"
            className="text-muted-foreground"
            onClick={() => {
              setUsed(true);
              setOpen(true);
            }}
            aria-label="Jump to"
          >
            <Search />
            <kbd className="hidden font-sans text-xs sm:inline">Ctrl K</kbd>
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={resolved === "dark" ? "Light theme" : "Dark theme"}
            onClick={() => setTheme(resolved === "dark" ? "light" : "dark")}
          >
            {resolved === "dark" ? <Sun /> : <Moon />}
          </Button>
        </nav>
      </header>
      <main className="mx-auto grid w-full grid-cols-1 max-w-5xl min-w-0 flex-1 content-start gap-6 px-4 pt-4 pb-12 sm:px-6">
        {children}
      </main>
      <Footer />
      {used && (
        <React.Suspense fallback={null}>
          <Palette open={open} setOpen={setOpen} pages={jumps} onDemo={onDemo} />
        </React.Suspense>
      )}
      <Toaster position="bottom-right" />
    </div>
  );
}

function Footer() {
  const [here, setHere] = React.useState<Site | null>(null);
  React.useEffect(() => {
    void site().then(setHere, () => {});
  }, []);
  return (
    <footer
      id="footer"
      className="text-muted-foreground mx-auto w-full max-w-5xl px-4 py-6 font-mono text-xs break-all sm:px-6"
    >
      {here && (
        <>
          <a className="hover:text-foreground underline" href={`${here.repo}/commit/${here.commit}`}>
            commit {here.commit.slice(0, 12)}
          </a>
          {here.run && (
            <>
              {" · "}
              <a className="hover:text-foreground underline" href={here.run}>
                CI run
              </a>
            </>
          )}
          {here.image && ` · ${here.image}`}
          {` · gtfs-validator ${here.validator.version} · JAR ${here.validator.jar_sha256}`}
        </>
      )}
    </footer>
  );
}

/** A line that says what is happening now; empty means nothing. */
export function Progress({ text }: { text: string }) {
  return (
    <p id="progress" role="status" hidden={!text} className="text-muted-foreground flex items-center gap-2 font-mono text-sm">
      {text && <span className="bg-primary size-2 animate-pulse rounded-full" aria-hidden />}
      {text}
    </p>
  );
}

/** The error of the page, in one sentence. */
export function Message({ text }: { text: string }) {
  if (!text) return null;
  return (
    <p id="message" role="status" className="border-destructive/40 text-destructive rounded-md border px-3 py-2 text-sm">
      {text}
    </p>
  );
}
