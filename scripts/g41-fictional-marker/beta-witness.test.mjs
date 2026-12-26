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
  const tokens = Object.fromEntries(["desktop", "portal", "provisioner", "card_desktop", "card_portal", "card_provisioner"].map(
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
  assert.equal((await send("card_provisioner", { op: "provision", pair: start }, "/v1/card-marker")).status, 404);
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

test("card, directory and account revisions never share credentials, state, or pending writes", async (t) => {
  const persist = await mkdtemp(join(tmpdir(), "ltm-beta-channels-"));
  const root = fileURLToPath(new URL(".", import.meta.url));
  const names = ["desktop", "portal", "provisioner", "card_desktop", "card_portal", "card_provisioner",
    "directory_desktop", "directory_portal", "directory_provisioner"];
  const tokens = Object.fromEntries(names.map((name) => [name, randomBytes(32).toString("base64url")]));
  const hash = (token) => createHash("sha256").update(token).digest("hex");
  let mf;
  t.after(async () => { await mf?.dispose(); await rm(persist, { recursive: true, force: true }); });
  const startWorker = (overrides = {}) => {
    mf = new Miniflare({ ...convertV4MiniflareOptions({
      host: "127.0.0.1", cf: false, modulesRoot: root,
      modules: ["beta-witness.mjs", "worker.mjs", "marker.mjs"].map(
        (file) => ({ type: "ESModule", path: join(root, file) })),
      compatibilityDate: "2026-12-01", compatibilityFlags: ["nodejs_compat"],
      durableObjects: { MARKER: { className: "BetaPairMarker", useSQLite: true } },
      bindings: {
        ...Object.fromEntries(names.map((name) => [`LTM_${name.toUpperCase()}_TOKEN_SHA256`, hash(tokens[name])])),
        LTM_WITNESS_ENABLED: "1",
        LTM_WITNESS_HOST: "witness.example.test",
        LTM_CARD_WITNESS_ENABLED: "1",
        LTM_DIRECTORY_WITNESS_ENABLED: "1",
        ...overrides,
      },
    }), resourcePersistencePath: persist });
  };
  const send = async (role, data, path = "/v1/card-marker") => (await mf.dispatchFetch(origin + path, {
    method: "POST",
    headers: { "content-type": "application/json", authorization: `Bearer ${tokens[role]}` },
    body: JSON.stringify(data),
  })).status;
  const cards = { desktop: { revision: 1, digest: "d".repeat(64) }, portal: { revision: 1, digest: "e".repeat(64) } };
  const accountPath = "/v1/marker";
  const directoryPath = "/v1/directory-marker";
  const directory = { desktop: { revision: 1, digest: "1".repeat(64) },
    portal: { revision: 1, digest: "2".repeat(64) } };
  startWorker({ LTM_CARD_DESKTOP_TOKEN_SHA256: hash(tokens.desktop) });
  assert.equal(await send("directory_provisioner", { op: "provision", pair: directory }, directoryPath), 401);
  assert.equal(await send("desktop", { op: "verify", pair: cards }), 401);
  assert.equal(await send("provisioner", { op: "provision", pair: start }, accountPath), 201);
  await mf.dispose();
  startWorker();
  assert.equal(await send("desktop", { op: "verify", pair: cards }), 401);
  assert.equal(await send("card_desktop", { op: "verify", pair: start }, accountPath), 401);
  assert.equal(await send("card_provisioner", { op: "provision", pair: cards }), 201);
  assert.equal(await send("card_provisioner", { op: "provision", pair: directory }, directoryPath), 401);
  assert.equal(await send("directory_provisioner", { op: "provision", pair: directory }, directoryPath), 201);
  assert.equal(await send("directory_portal", { op: "verify", pair: cards }, directoryPath), 409);
  assert.equal(await send("card_portal", { op: "prepare", pair: cards, ...held }), 403);
  assert.equal(await send("card_desktop", { op: "prepare", pair: cards, ...held }), 200);
  assert.equal(await send("card_portal", { op: "verify", pair: cards }), 409);
  assert.equal(await send("portal", { op: "verify", pair: start }, accountPath), 200);
  const updated = { ...cards, desktop: { revision: 2, digest: "f".repeat(64) } };
  assert.equal(await send("card_desktop", { op: "finish", pair: updated, ...held }), 200);
  await mf.dispose();
  startWorker();
  assert.equal(await send("card_portal", { op: "verify", pair: updated }), 200);
  assert.equal(await send("directory_portal", { op: "verify", pair: directory }, directoryPath), 200);
  assert.equal(await send("directory_provisioner", { op: "provision", pair: directory }, directoryPath), 409);
  assert.equal(await send("card_portal", { op: "verify", pair: cards }), 409);
  assert.equal(await send("portal", { op: "verify", pair: start }, accountPath), 200);
  assert.equal(await send("card_portal", { op: "verify", pair: updated, account: "not metadata" }), 400);
});
