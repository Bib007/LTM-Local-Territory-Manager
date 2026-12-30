/** Private stdio bridge for the fictional V2 runtime. No public route. */
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

const args = process.argv.slice(2);
if (args.length && (args.length !== 2 || args[0] !== "--persist" || !args[1].startsWith("/"))) {
  throw new Error("Provide an explicit private persistence directory");
}
const dir = args[1] ?? await mkdtemp(join(tmpdir(), "ltm-g41-bridge-"));
const root = fileURLToPath(new URL(".", import.meta.url));
let mf;
try {
  mf = new Miniflare({ ...convertV4MiniflareOptions({
    host: "127.0.0.1",
    cf: false,
    modulesRoot: root,
    modules: ["worker.mjs", "marker.mjs"].map((file) => ({
      type: "ESModule", path: join(root, file),
    })),
    compatibilityDate: "2026-12-01",
    durableObjects: { MARKER: { className: "FictionalPairMarker", useSQLite: true } },
  }), resourcePersistencePath: dir });
  const ns = await mf.getDurableObjectNamespace("MARKER");
  const marker = ns.get(ns.idFromName("fictional-pair"));
  for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
    const response = await marker.fetch("https://marker.invalid/fixture", {
      method: "POST", body: line,
    });
    console.log(JSON.stringify({ status: response.status, ...(await response.json()) }));
  }
} finally {
  await mf?.dispose();
  if (!args.length) await rm(dir, { recursive: true, force: true });
}
