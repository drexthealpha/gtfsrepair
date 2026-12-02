import { rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const here = (path: string) => fileURLToPath(new URL(path, import.meta.url));
const out = here("../web");

/**
 * job.html and trace.html are also served by the app at /jobs/<id> and /jobs/<id>/trace, where a
 * relative address would point under /jobs/. Their icon, styles and scripts are written by a small
 * script that picks the root: "/" in the app, "./" on GitHub Pages.
 */
function rootedAssets(pages: string[]): Plugin {
  return {
    name: "rooted-assets",
    transformIndexHtml: {
      order: "post",
      handler(html, context) {
        if (!pages.some((page) => context.filename.endsWith(page))) return html;
        const tags: string[] = ['<link rel="icon" href="./icon.svg" type="image/svg+xml">'];
        const asset = /\s*<(script|link)\b[^>]*\b(?:src|href)="\.\/assets\/[^"]+"[^>]*>(?:<\/script>)?/g;
        const rest = html.replace(asset, (tag) => {
          tags.push(tag.trim());
          return "";
        });
        // "</" is written as "<\/" so the tags do not end this script early.
        const written = JSON.stringify(tags.join("")).replaceAll("</", "<\\/");
        const loader = [
          "<script>",
          "      (() => {",
          '        const root = location.pathname.includes("/jobs/") ? "/" : "./";',
          `        document.write(${written}.replaceAll('="./', '="' + root));`,
          "      })();",
          "    </script>",
        ].join("\n");
        return rest.replace("</head>", `    ${loader}\n  </head>`);
      },
    },
  };
}

// The pages are built into web/, next to the files the tab mode needs (engine.js, tabjob.js,
// verify.js, site.json, recorded/ and the rest), which stay as they are.
export default defineConfig(({ command }) => {
  if (command === "build") rmSync(`${out}/assets`, { recursive: true, force: true });
  return {
    root: here("."),
    base: "./",
    publicDir: false,
    plugins: [react(), tailwindcss(), rootedAssets(["job.html", "trace.html"])],
    resolve: { alias: { "@": here("./src") } },
    build: {
      outDir: out,
      emptyOutDir: false,
      assetsDir: "assets",
      target: "es2022",
      reportCompressedSize: true,
      rollupOptions: {
        input: {
          index: here("index.html"),
          job: here("job.html"),
          trace: here("trace.html"),
          health: here("health.html"),
        },
      },
    },
    server: { proxy: { "/api": "http://127.0.0.1:8080" } },
  };
});
