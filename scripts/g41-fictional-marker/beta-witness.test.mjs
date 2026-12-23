import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

const start = { desktop: { revision: 1, digest: "a".repeat(64) }, portal: { revision: 1, digest: "b".repeat(64) } };
const next = { ...start, desktop: { revision: 2, digest: "c".repeat(64) } };
const held = { side: "desktop", ticket: "1".repeat(32) };
const origin = "https://witness.example.test";

test("the beta endpoint compares the current pair after restart and limits writes to the authenticated app", async (t) => {
  const persist = await mkdtemp(join(tmpdir(), "ltm-beta-marker-"));
  const root = fileURLToPath(new URL(".", import.meta.url));
  const tokens = Object.fromEntries(["desktop", "portal", "provisioner"].map(
    (name) => [name, randomBytes(32).toString("base64url")]));
  let mf;
  t.after(async () => { await mf?.dispose(); await rm(persist, { recursive: true, force: true }); });
  const startApp = (overrides = {}) => {
    mf = new Miniflare({ ...convertV4MiniflareOptions({
      host: "127.0.0.1", cf: false, modulesRoot: root,
      modules: ["beta-witness.mjs", "worker.mjs", "marker.mjs"].map(
        (file) => ({ type: "ESModule", path: join(root, file) })),
      compatibilityDate: "2026-12-01", compatibilityFlags: ["nodejs_compat"],
      durableObjects: { MARKER: { className: "BetaPairMarker", useSQLite: true } },
      bindings: {
        ...Object.fromEntries(Object.entries(tokens).map(
          ([name, key]) => [`LTM_${name.toUpperCase()}_TOKEN_SHA256`, createHash("sha256").update(key).digest("hex")])),
        LTM_WITNESS_ENABLED: "1",
        LTM_WITNESS_HOST: "witness.example.test",
        ...overrides,
      },
    }), resourcePersistencePath: persist });
  };
  const send = async (role, data, path = "/v1/marker", host = origin) => mf.dispatchFetch(host + path, {
    method: "POST",
    headers: { "content-type": "application/json", ...(role ? { authorization: `Bearer ${tokens[role]}` } : {}) },
    body: JSON.stringify(data),
  });

  startApp({ LTM_WITNESS_ENABLED: "0" });
  assert.equal((await send("provisioner", { op: "provision", pair: start })).status, 404);
  await mf.dispose();
  startApp();
  assert.equal((await send("provisioner", { op: "provision", pair: start }, "/fixture")).status, 404);
  assert.equal((await send("desktop", { op: "verify", pair: start }, "/v1/marker", "https://other.example.test")).status, 404);
  assert.equal((await send(null, { op: "provision", pair: start })).status, 401);
  assert.equal((await send("desktop", { op: "provision", pair: start })).status, 403);
  assert.equal((await send("provisioner", { op: "provision", pair: start })).status, 201);
  assert.equal((await send("provisioner", { op: "verify", pair: start })).status, 403);
  assert.equal((await send("portal", { op: "prepare", pair: start, ...held })).status, 403);
  assert.equal((await send("desktop", { op: "prepare", pair: start, ...held })).status, 200);
  assert.equal((await send("portal", { op: "verify", pair: start })).status, 409);
  assert.equal((await send("desktop", { op: "finish", pair: next, ...held })).status, 200);
  await mf.dispose();
  startApp();
  assert.equal((await send("portal", { op: "verify", pair: start })).status, 409);
  const response = await send("portal", { op: "verify", pair: next });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(await response.json(), { state: "verified" });
  assert.equal((await send("portal", { op: "verify", padding: "x".repeat(1200), pair: next })).status, 400);
  assert.equal((await send("provisioner", { op: "provision", pair: start })).status, 409);
});
