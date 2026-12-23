/** Isolated HTTPS entrance to the real fictional version Worker. CI only. */
import { readFile, lstat } from "node:fs/promises";
import { createServer } from "node:https";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

const host = "ltm-beta-version.test", origin = `https://${host}`;
const format = /^[0-9a-f]{64}$/;
const root = fileURLToPath(new URL(".", import.meta.url));
if (process.env.LTM_ISOLATED_HAOS_WITNESS !== "1" || process.argv.length !== 2)
  throw new Error("Isolated Supervisor witness only");

async function input(name, max = 4096) {
  const path = "/run/fixture/" + name;
  const info = await lstat(path);
  if (!info.isFile() || info.nlink !== 1 || info.uid !== process.getuid()
      || (info.mode & 0o077) || info.size < 1 || info.size > max)
    throw new Error("Invalid private witness input");
  return readFile(path);
}
const bindings = JSON.parse(await input("marker-role-digests.json"));
const keys = ["LTM_DESKTOP_TOKEN_SHA256","LTM_PORTAL_TOKEN_SHA256","LTM_PROVISIONER_TOKEN_SHA256"];
if (Object.keys(bindings).length !== keys.length || keys.some(k => !format.test(bindings[k] ?? ""))
    || new Set(Object.values(bindings)).size !== keys.length)
  throw new Error("Invalid independent witness roles");
const mf = new Miniflare({
  ...convertV4MiniflareOptions({
    host: "127.0.0.1", cf: false, modulesRoot: root,
    modules: ["beta-witness.mjs", "worker.mjs", "marker.mjs"].map(
      file => ({ type: "ESModule", path: join(root, file) })),
    compatibilityDate: "2026-12-01", compatibilityFlags: ["nodejs_compat"],
    durableObjects: { MARKER: { className: "BetaPairMarker", useSQLite: true } },
    bindings: {...bindings, LTM_WITNESS_ENABLED: "1", LTM_WITNESS_HOST: host},
  }), resourcePersistencePath: "/var/lib/marker",
});

async function provisionOnce() {
  const provisioner = JSON.parse(await input("marker-provisioner.json"));
  if (provisioner.origin !== origin || !/^[A-Za-z0-9_-]{43}$/.test(provisioner.token))
    throw new Error("Invalid provisioner");
  const reply = await mf.dispatchFetch(origin + "/v1/marker", {
    method: "POST",
    headers: {"content-type": "application/json", authorization: `Bearer ${provisioner.token}`},
    body: await input("marker-provision.json", 1024),
  });
  // A fresh data volume must not contain a previous namespace or permit a
  // second provision. Loss of this service stops writes; it does not reset.
  if (reply.status !== 201 || (await reply.json()).state !== "provisioned")
    throw new Error("Initial pair was not provisioned");
}

try {
  await provisionOnce();
  const server = createServer({
    key: await input("witness.key"),
    cert: await input("witness.crt"),
    minVersion: "TLSv1.2",
    requestTimeout: 5000,
    headersTimeout: 4000,
    keepAliveTimeout: 1000,
    maxHeaderSize: 4096,
  }, async (req, res) => {
    const reply = (code, state) => {
      res.writeHead(code, {"content-type": "application/json", "cache-control": "no-store"});
      res.end(JSON.stringify({state}));
    };
    try {
      if (req.method !== "POST" || req.url !== "/v1/marker" || req.headers.host !== host)
        return reply(404, "not_found");
      const length = req.headers["content-length"];
      if (!/^[1-9][0-9]{0,3}$/.test(length ?? "") || Number(length) > 1024
          || req.headers["content-type"] !== "application/json")
        return reply(400, "invalid");
      const chunks = [];
      let size = 0;
      for await (const chunk of req) {
        size += chunk.length;
        if (size > Number(length)) return reply(400, "invalid");
        chunks.push(chunk);
      }
      if (size !== Number(length)) return reply(400, "invalid");
      const response = await mf.dispatchFetch(origin + "/v1/marker", {
        method: "POST", headers: {"content-type": "application/json",
          authorization: req.headers.authorization ?? ""}, body: Buffer.concat(chunks),
      });
      const {state} = await response.json();
      return reply(response.status, state);
    } catch {
      return reply(503, "unavailable");
    }
  });
  server.maxConnections = 12;
  server.on("clientError", (_error, socket) => socket.destroy());
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    // This nonprivileged container has no published host port and is placed
    // inside the nested Supervisor's private network only.
    server.listen(443, "0.0.0.0", resolve);
  });
  console.log("Isolated HAOS HTTPS version witness ready.");
  await new Promise(resolve => {
    process.once("SIGTERM", resolve);
    process.once("SIGINT", resolve);
  });
  await new Promise(resolve => server.close(resolve));
} finally {
  await mf.dispose();
}
