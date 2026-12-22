import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { initialize, markerOperation } from "./marker.mjs";

const initial = {
  desktop: { revision: 1, digest: "a".repeat(64) },
  portal: { revision: 1, digest: "b".repeat(64) },
};
const desktop2 = { ...initial, desktop: { revision: 2, digest: "c".repeat(64) } };
const both2 = { ...desktop2, portal: { revision: 2, digest: "d".repeat(64) } };
const desktop = { side: "desktop", ticket: "1".repeat(32) };
const portal = { side: "portal", ticket: "2".repeat(32) };
const request = (op, pair, hold) => ({ op, pair, ...hold });

function sqlite(path) {
  const db = new DatabaseSync(path);
  const storage = {
    sql: { exec: (query, ...values) => {
      if (/^SELECT /.test(query)) return { toArray: () => db.prepare(query).all(...values) };
      db.prepare(query).run(...values);
    } },
    transactionSync: (run) => {
      db.exec("BEGIN IMMEDIATE");
      try {
        const result = run();
        db.exec("COMMIT");
        return result;
      } catch (error) {
        db.exec("ROLLBACK");
        throw error;
      }
    },
  };
  initialize(storage.sql);
  return { close: () => db.close(), send: (data) => markerOperation(storage, data) };
}

async function fixture(t) {
  const dir = await mkdtemp(join(tmpdir(), "ltm-g41-pair-"));
  const path = join(dir, "marker.sqlite");
  let db = sqlite(path);
  t.after(async () => { db.close(); await rm(dir, { recursive: true, force: true }); });
  return {
    send: (data) => db.send(data).status,
    restart: () => { db.close(); db = sqlite(path); },
  };
}

test("both current guards are required, after either or both sides roll back", async (t) => {
  const { send, restart } = await fixture(t);
  assert.equal(send(request("verify", initial)), 409);
  assert.equal(send(request("provision", desktop2)), 409);
  assert.equal(send(request("provision", initial)), 201);
  assert.equal(send(request("prepare", initial, desktop)), 200);
  assert.equal(send(request("finish", desktop2, desktop)), 200);
  assert.equal(send(request("prepare", desktop2, portal)), 200);
  assert.equal(send(request("finish", both2, portal)), 200);
  restart();
  for (const old of [initial, desktop2, { ...both2, desktop: initial.desktop },
    { ...both2, portal: { ...both2.portal, digest: "e".repeat(64) } }]) {
    assert.equal(send(request("verify", old)), 409);
    assert.equal(send(request("prepare", old, desktop)), 409);
  }
  assert.equal(send(request("provision", initial)), 409);
  assert.equal(send(request("verify", both2)), 200);
});

test("competing peer or invalid completion never clears a durable hold", async (t) => {
  const { send, restart } = await fixture(t);
  assert.equal(send(request("provision", initial)), 201);
  assert.equal(send(request("prepare", initial, desktop)), 200);
  assert.equal(send(request("prepare", initial, portal)), 409);
  for (const [result, hold] of [[desktop2, portal], [both2, desktop], [initial, desktop],
    [desktop2, { ...desktop, ticket: "3".repeat(32) }]]) {
    assert.equal(send(request("finish", result, hold)), 409);
  }
  restart();
  for (const state of [initial, desktop2]) {
    assert.equal(send(request("verify", state)), 409);
    assert.equal(send(request("prepare", state, desktop)), 409);
  }
});

test("only fixed revision and digest fields are accepted", async (t) => {
  const { send } = await fixture(t);
  assert.equal(send(request("provision", initial)), 201);
  assert.equal(send(request("prepare", { ...initial, card: "TEST-001" }, desktop)), 400);
  assert.equal(send(request("prepare", { ...initial, portal: { ...initial.portal, name: "TEST" } }, desktop)), 400);
  assert.equal(send(request("prepare", initial, { ...desktop, recovery: true })), 400);
  assert.equal(send(request("verify", initial)), 200);
});
