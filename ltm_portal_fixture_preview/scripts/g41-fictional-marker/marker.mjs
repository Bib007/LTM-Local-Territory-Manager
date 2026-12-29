const HEX64 = /^[0-9a-f]{64}$/;
const HEX32 = /^[0-9a-f]{32}$/;
const sides = ["desktop", "portal"];
const own = (value, names) => value !== null && typeof value === "object" &&
  !Array.isArray(value) && Object.keys(value).length === names.length &&
  names.every((name) => Object.hasOwn(value, name));
const revision = (value) => Number.isSafeInteger(value) && value >= 1;
const marker = (value) => own(value, ["revision", "digest"]) &&
  revision(value.revision) && typeof value.digest === "string" && HEX64.test(value.digest);
const pair = (value) => own(value, sides) && sides.every((side) => marker(value[side]));
const sameMarker = (left, right) => left.revision === right.revision && left.digest === right.digest;
const same = (left, right) => sides.every((side) => sameMarker(left[side], right[side]));
const ticket = (value) => typeof value === "string" && HEX32.test(value);
const response = (status, state) => Response.json({ state }, { status });

export function initialize(sql) {
  sql.exec(`CREATE TABLE IF NOT EXISTS marker (
      slot INTEGER PRIMARY KEY CHECK (slot = 1),
      committed TEXT NOT NULL,
      held_side TEXT CHECK (held_side IN ('desktop', 'portal')),
      held_ticket TEXT,
      CHECK ((held_side IS NULL) = (held_ticket IS NULL))
    )`);
}

export function markerOperation(storage, data) {
  const sql = storage.sql;
  return storage.transactionSync(() => {
    const row = sql.exec("SELECT * FROM marker WHERE slot = 1").toArray()[0];
    if (own(data, ["op", "pair"]) && data.op === "provision" && pair(data.pair)) {
      if (row || sides.some((side) => data.pair[side].revision !== 1)) {
        return response(409, "denied");
      }
      sql.exec("INSERT INTO marker (slot, committed) VALUES (1, ?)",
        JSON.stringify(data.pair));
      return response(201, "provisioned");
    }
    if (!row) return response(409, "denied");

    const current = JSON.parse(row.committed);
    if (own(data, ["op", "pair"]) && data.op === "verify" && pair(data.pair)) {
      return !row.held_ticket && same(current, data.pair)
        ? response(200, "verified") : response(409, "denied");
    }
    if (!own(data, ["op", "pair", "side", "ticket"]) || !pair(data.pair) ||
        !sides.includes(data.side) || !ticket(data.ticket)) {
      return response(400, "invalid");
    }
    if (data.op === "prepare") {
      if (row.held_ticket || !same(current, data.pair)) return response(409, "denied");
      sql.exec("UPDATE marker SET held_side = ?, held_ticket = ? WHERE slot = 1",
        data.side, data.ticket);
      return response(200, "held");
    }
    if (data.op === "finish") {
      const other = data.side === "desktop" ? "portal" : "desktop";
      const before = current[data.side];
      const after = data.pair[data.side];
      if (row.held_side !== data.side || row.held_ticket !== data.ticket ||
          after.revision !== before.revision + 1 || after.digest === before.digest ||
          !sameMarker(current[other], data.pair[other])) {
        return response(409, "denied");
      }
      sql.exec("UPDATE marker SET committed = ?, held_side = NULL, held_ticket = NULL WHERE slot = 1",
        JSON.stringify(data.pair));
      return response(200, "committed");
    }
    return response(400, "invalid");
  });
}
