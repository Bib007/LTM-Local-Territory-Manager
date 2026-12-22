import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

const start = {
  desktop: { revision: 1, digest: "a".repeat(64) },
  portal: { revision: 1, digest: "b".repeat(64) },
};

test("workerd arbitrates one write and persists a hold across runtime restarts", async (t) => {
  const persist = await mkdtemp(join(tmpdir(), "ltm-g41-workerd-"));
  const root = fileURLToPath(new URL(".", import.meta.url));
  let mf;
  t.after(async () => { await mf?.dispose(); await rm(persist, { recursive: true, force: true }); });
  const app = async () => {
    mf = new Miniflare({ ...convertV4MiniflareOptions({
      host: "127.0.0.1",
      cf: false,
      modulesRoot: root,
      modules: ["worker.mjs", "marker.mjs"].map((file) => ({
        type: "ESModule", path: join(root, file),
      })),
      compatibilityDate: "2026-12-01",
      durableObjects: { MARKER: { className: "FictionalPairMarker", useSQLite: true } },
    }), resourcePersistencePath: persist });
    const ns = await mf.getDurableObjectNamespace("MARKER");
    const stub = ns.get(ns.idFromName("fictional-pair"));
    return async (op, pair, hold) => (await stub.fetch("https://marker.invalid/fixture", {
      method: "POST", body: JSON.stringify({ op, pair, ...hold }),
    })).status;
  };
  let send = await app();
  assert.equal((await mf.dispatchFetch("https://marker.invalid/fixture", { method: "POST" })).status, 404);
  assert.equal(await send("provision", start), 201);
  const contenders = [{ side: "desktop", ticket: "1".repeat(32) }, { side: "portal", ticket: "2".repeat(32) }];
  const answers = await Promise.all(contenders.map((hold) => send("prepare", start, hold)));
  assert.deepEqual([...answers].sort(), [200, 409]);
  const winner = contenders[answers.indexOf(200)];
  const next = { ...start, [winner.side]: { revision: 2, digest: "c".repeat(64) } };
  assert.equal(await send("finish", next, winner), 200);

  await mf.dispose();
  send = await app();
  assert.equal(await send("verify", next), 200);
  assert.equal(await send("verify", start), 409);
  assert.equal(await send("prepare", next, { ...winner, ticket: "3".repeat(32) }), 200);
  await mf.dispose();
  send = await app();
  assert.equal(await send("verify", next), 409);
  assert.equal(await send("verify", start), 409);
  assert.equal(await send("provision", start), 409);
  assert.equal(await send("finish", next, { ...winner, ticket: "3".repeat(32) }), 409);
});
