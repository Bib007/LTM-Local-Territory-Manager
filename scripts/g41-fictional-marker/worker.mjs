/** Disposable SQLite marker for the paired G41 trial. No public route or app wiring. */
import { DurableObject } from "cloudflare:workers";

import { initialize, markerOperation } from "./marker.mjs";

const response = (status, state) => Response.json({ state }, { status });

export class FictionalPairMarker extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.storage = ctx.storage;
    initialize(this.storage.sql);
  }

  async fetch(request) {
    if (request.method !== "POST" || new URL(request.url).pathname !== "/fixture") {
      return response(404, "not_found");
    }
    let data;
    try {
      const body = await request.text();
      if (body.length > 1024) return response(400, "invalid");
      data = JSON.parse(body);
    } catch {
      return response(400, "invalid");
    }

    return markerOperation(this.storage, data);
  }
}

// The fixture is accessed by a local Miniflare test binding, never as a public Worker.
export default { fetch: () => response(404, "not_found") };
