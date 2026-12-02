import * as React from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { ThemeProvider } from "@/lib/theme";
import { Home } from "@/pages/Home";

const loadJob = () => import("@/pages/Job");
const Job = React.lazy(loadJob);
const Trace = React.lazy(() => import("@/pages/Trace"));
const Health = React.lazy(() => import("@/pages/Health"));

type Page = "home" | "job" | "trace" | "health";

export function App() {
  const [page, setPage] = React.useState<Page>((document.body.dataset["page"] as Page) ?? "home");
  React.useEffect(() => {
    const back = () => location.reload();
    addEventListener("popstate", back);
    return () => removeEventListener("popstate", back);
  }, []);
  // A job in this tab is shown in this document, so the loaded Python and Java are kept.
  const showTabJob = React.useCallback((id: string) => {
    history.pushState({}, "", `job.html?run=${id}`);
    document.title = "Job, gtfsrepair";
    setPage("job");
  }, []);
  // A server job is shown in this document too: no second page load before its first line.
  const showServerJob = React.useCallback((href: string) => {
    history.pushState({}, "", href);
    document.title = "Job, gtfsrepair";
    setPage("job");
  }, []);
  React.useEffect(() => {
    if (page === "home") void loadJob();
  }, [page]);
  return (
    <ThemeProvider>
      <React.Suspense fallback={<Waiting />}>
        {page === "home" && <Home onTabJob={showTabJob} onServerJob={showServerJob} />}
        {page === "job" && <Job />}
        {page === "trace" && <Trace />}
        {page === "health" && <Health />}
      </React.Suspense>
    </ThemeProvider>
  );
}

function Waiting() {
  return (
    <div className="mx-auto grid w-full grid-cols-1 max-w-5xl gap-4 px-4 py-16 sm:px-6" aria-hidden>
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-24 w-full" />
      <Skeleton className="h-48 w-full" />
    </div>
  );
}
