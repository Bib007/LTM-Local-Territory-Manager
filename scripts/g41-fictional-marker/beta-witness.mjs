/** HAOS Beta's version check. No card, account, address or IB payload. */
import { Buffer } from "node:buffer";
import { createHash, timingSafeEqual } from "node:crypto";
export { FictionalPairMarker as BetaPairMarker } from "./worker.mjs";

const ROLES = ["desktop", "portal", "provisioner"];
const reply = (status, state) => Response.json({ state }, {
  status, headers: { "cache-control": "no-store" },
});

async function readJSON(request) {
  const size = 1024;
  if (!request.body) throw new Error("Missing body");
  const reader = request.body.getReader();
  const bytes = new Uint8Array(size);
  let length = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value.length > size - length) {
        await reader.cancel();
        throw new Error("Too large");
      }
      bytes.set(value, length);
      length += value.length;
    }
  } finally { reader.releaseLock(); }
  return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, length)));
}

const ACCOUNT = { prefix: "LTM_", marker: "haos-beta-pair-v1" };
const CARDS = { prefix: "LTM_CARD_", marker: "haos-beta-cards-v1" };
const DIRECTORY = { prefix: "LTM_DIRECTORY_", marker: "haos-beta-directory-v1" };

function hashes(env, channel) {
  const values = ROLES.map((role) => env[`${channel.prefix}${role.toUpperCase()}_TOKEN_SHA256`]);
  return values.every((value) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value)) &&
    new Set(values).size === ROLES.length ? values : null;
}

function caller(request, expected) {
  if (!expected) return null;
  const supplied = /^Bearer ([A-Za-z0-9_-]{43})$/.exec(request.headers.get("authorization") ?? "")?.[1];
  if (!supplied) return null;
  const hash = createHash("sha256").update(supplied, "ascii").digest();
  const matches = expected.map((value) => timingSafeEqual(hash, Buffer.from(value, "hex")));
  return ROLES[matches.indexOf(true)] ?? null;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (env.LTM_WITNESS_ENABLED !== "1" || typeof env.LTM_WITNESS_HOST !== "string" ||
        url.protocol !== "https:" || url.host !== env.LTM_WITNESS_HOST ||
        url.search || request.method !== "POST") {
      return reply(404, "not_found");
    }
    const isCards = url.pathname === "/v1/card-marker";
    const isDirectory = url.pathname === "/v1/directory-marker";
    if (!(url.pathname === "/v1/marker" ||
          (isCards && env.LTM_CARD_WITNESS_ENABLED === "1") ||
          (isDirectory && env.LTM_DIRECTORY_WITNESS_ENABLED === "1"))) {
      return reply(404, "not_found");
    }
    const accountHashes = hashes(env, ACCOUNT);
    const cardHashes = (isCards || isDirectory) ? hashes(env, CARDS) : null;
    const directoryHashes = isDirectory ? hashes(env, DIRECTORY) : null;
    // Every configured writer/provisioner is unique, including across channels.
    // The directory capsule never advances or resets the earlier card journal.
    const distinct = (...groups) => groups.every(Boolean) &&
      new Set(groups.flat()).size === groups.length * ROLES.length;
    if ((isCards && !distinct(accountHashes, cardHashes)) ||
        (isDirectory && !distinct(accountHashes, cardHashes, directoryHashes))) {
      return reply(401, "denied");
    }
    const channel = isDirectory ? DIRECTORY : isCards ? CARDS : ACCOUNT;
    const role = caller(request, isDirectory ? directoryHashes : isCards ? cardHashes : accountHashes);
    if (!role) return reply(401, "denied");
    if (request.headers.get("content-type") !== "application/json") return reply(400, "invalid");
    let data;
    try { data = await readJSON(request); } catch { return reply(400, "invalid"); }

    if (role === "provisioner" ? data?.op !== "provision" :
        !(data?.op === "verify" ||
          (["prepare", "finish"].includes(data?.op) && data.side === role))) {
      return reply(403, "denied");
    }

    // Fixed, independent journals. No requester can supply a namespace or reset one.
    const marker = env.MARKER.get(env.MARKER.idFromName(channel.marker));
    const result = await marker.fetch("https://marker.invalid/fixture", {
      method: "POST", body: JSON.stringify(data),
    });
    return new Response(result.body, { status: result.status, headers: {
      "content-type": "application/json",
      "cache-control": "no-store",
    } });
  },
};
