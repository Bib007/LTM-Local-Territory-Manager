/** Isolated HTTPS entrance to the real fictional version Worker. CI only. */
import { readFile, lstat } from "node:fs/promises";
import { createServer } from "node:https";
import { DatabaseSync } from "node:sqlite";
import gateway from "./beta-witness.mjs";
import { initialize, markerOperation } from "./marker.mjs";

const host = process.env.LTM_ISOLATED_HAOS_WITNESS_HOST ?? "ltm-beta-version.test";
if (!["ltm-beta-version.test","ltm-beta-cards-version.test"].includes(host))
  throw new Error("Unrecognized isolated witness hostname");
const origin = `https://${host}`;
const format = /^[0-9a-f]{64}$/;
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
// Use the very same gateway and atomic state transitions as the Worker.
// Only Cloudflare's SQLite/storage API is adapted for the nested CI image.
process.umask(0o077);
const db = new DatabaseSync("/var/lib/marker/fixture.sqlite3");
const storage = {
  sql: { exec(query, ...values) {
    const statement = db.prepare(query);
    if (statement.columns().length) return { toArray: () => statement.all(...values) };
    statement.run(...values);
    return { toArray: () => [] };
  } },
  transactionSync(operation) {
    db.exec("BEGIN IMMEDIATE");
    try {
      const result = operation();
      db.exec("COMMIT");
      return result;
    } catch (error) {
      db.exec("ROLLBACK");
      throw error;
    }
  },
};
initialize(storage.sql);
const markerName = "haos-beta-pair-v1";
const env = { ...bindings, LTM_WITNESS_ENABLED: "1", LTM_WITNESS_HOST: host,
  MARKER: {
    idFromName(name) {
      if (name !== markerName) throw new Error("Unrecognized isolated marker");
      return name;
    },
    get(name) {
      if (name !== markerName) throw new Error("Unrecognized isolated marker");
      return { async fetch(url, request) {
        if (url !== "https://marker.invalid/fixture" || request.method !== "POST"
            || typeof request.body !== "string" || request.body.length > 1024)
          return Response.json({state:"invalid"}, {status:400});
        return markerOperation(storage, JSON.parse(request.body));
      } };
    },
  },
};
const dispatch = (url, options) => gateway.fetch(new Request(url, options), env);

async function provisionOnce() {
  const provisioner = JSON.parse(await input("marker-provisioner.json"));
  if (provisioner.origin !== origin || !/^[A-Za-z0-9_-]{43}$/.test(provisioner.token))
    throw new Error("Invalid provisioner");
  const reply = await dispatch(origin + "/v1/marker", {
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
  const mode = process.env.LTM_ISOLATED_HAOS_WITNESS_MODE ?? "prepared";
  if (mode === "prepared") await provisionOnce();
  else if (mode !== "operator") throw new Error("Unrecognized isolated witness mode");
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
      const response = await dispatch(origin + "/v1/marker", {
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
  db.close();
}
