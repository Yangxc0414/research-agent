import { readFile, realpath, stat } from "node:fs/promises";
import { extname, isAbsolute, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const SITE_PREFIX = "/_site";
const SITE_ROOT = fileURLToPath(new URL("../../../../site/", import.meta.url));
const MEDIA_TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".ico": "image/x-icon",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".md": "text/plain; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".txt": "text/plain; charset=utf-8",
  ".webmanifest": "application/manifest+json"
};

function inside(root, file) {
  const path = relative(root, file);
  return path !== ".." && !path.startsWith(".." + sep) && !isAbsolute(path);
}

export function workbenchSite() {
  return {
    name: "research-agent:workbench-site",
    configureServer(server) {
      server.middlewares.use(SITE_PREFIX, async (request, response) => {
        if (request.method !== "GET" && request.method !== "HEAD") {
          response.writeHead(405, { Allow: "GET, HEAD" }).end();
          return;
        }
        try {
          const url = new URL(request.url ?? "/", "http://workbench.invalid");
          if (url.pathname === "/app/" || url.pathname === "/app" || url.pathname === "/app/index.html") {
            response.writeHead(302, { Location: "/" + url.search }).end();
            return;
          }
          const root = await realpath(SITE_ROOT);
          const path = resolve(root, "." + decodeURIComponent(url.pathname));
          if (!inside(root, path)) throw new Error("invalid path");
          let file = await realpath(path);
          if (!inside(root, file)) throw new Error("invalid path");
          if ((await stat(file)).isDirectory()) {
            if (!url.pathname.endsWith("/")) {
              response.writeHead(302, { Location: SITE_PREFIX + url.pathname + "/" + url.search }).end();
              return;
            }
            file = await realpath(resolve(file, "index.html"));
          }
          const mediaType = MEDIA_TYPES[extname(file)];
          if (!mediaType || !inside(root, file)) throw new Error("invalid file");
          const contents = await readFile(file);
          response.writeHead(200, { "Content-Type": mediaType, "Content-Length": contents.length, "Cache-Control": "no-cache" });
          response.end(request.method === "HEAD" ? undefined : contents);
        } catch {
          response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" }).end("站点页面未找到");
        }
      });
    }
  };
}
