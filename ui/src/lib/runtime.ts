// The tab mode runs Python and Java in this tab. Its files are served next to the pages and are
// loaded only when a job runs here, so they stay out of the bundle.
import type * as Engine from "../../../web/engine.js";
import type * as TabJob from "../../../web/tabjob.js";
import type * as Verify from "../../../web/verify.js";
import { root } from "./api";

const load = (name: string) => import(/* @vite-ignore */ new URL(`${root}${name}`, document.baseURI).href);

export const tabjob = (): Promise<typeof TabJob> => load("tabjob.js");
export const engine = (): Promise<typeof Engine> => load("engine.js");
export const verify = (): Promise<typeof Verify> => load("verify.js");
