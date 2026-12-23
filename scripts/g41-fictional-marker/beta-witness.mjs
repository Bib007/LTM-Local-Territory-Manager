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

function caller(request, env) {
  const expected = ROLES.map((role) => env[`LTM_${role.toUpperCase()}_TOKEN_SHA256`]);
  if (expected.some((value) => typeof value !== "string" || !/^[0-9a-f]{64}$/.test(value)) ||
      new Set(expected).size !== ROLES.length) return null;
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
        url.pathname !== "/v1/marker" || url.search || request.method !== "POST") {
      return reply(404, "not_found");
    }
    const role = caller(request, env);
    if (!role) return reply(401, "denied");
    if (request.headers.get("content-type") !== "application/json") return reply(400, "invalid");
    let data;
    try { data = await readJSON(request); } catch { return reply(400, "invalid"); }

    if (role === "provisioner" ? data?.op !== "provision" :
        !(data?.op === "verify" ||
          (["prepare", "finish"].includes(data?.op) && data.side === role))) {
      return reply(403, "denied");
    }

    // One pair per independent beta deployment, with no reset or caller-selected namespace.
    const marker = env.MARKER.get(env.MARKER.idFromName("haos-beta-pair-v1"));
    const result = await marker.fetch("https://marker.invalid/fixture", {
      method: "POST", body: JSON.stringify(data),
    });
    return new Response(result.body, { status: result.status, headers: {
      "content-type": "application/json",
      "cache-control": "no-store",
    } });
  },
};
