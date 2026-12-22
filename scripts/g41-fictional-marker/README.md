# G41: paired marker fixture

This is a local component of the fictional Desktop–Portal trial. It is not
called by either application and grants no sync authority. It is not packaged,
deployed, reachable through the Worker fetch handler, or tied to a Cloudflare
account. There is intentionally no Wrangler deployment configuration.

Use Node 24, then run `npm ci --ignore-scripts` and `npm test` in this folder.
The workerd test uses a local SQLite-backed Durable Object binding. SQLite
transactions compare both revision/digest pairs and hold one pending write.
The committed pair is verified on restart. If a write is unfinished, neither the
older nor the newer pair is accepted, even after restart. No automatic release
or re-provisioning is provided when a marker already exists.

Only two synthetic revision/digest pairs and a write ticket are accepted. Never
include a card number, address, opening key, account, invitation or IB data.
Cloudflare's [SQLite storage transactions](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)
are the underlying mechanism, not authorization for the application.

Next: bind the fixture marker to the exact D20 and D21 committed guards
under the existing app locks, before showing success or allowing another
writer. Exercise both applications, including an independently retained marker
when Desktop, Portal or both are restored. An isolated end-to-end pass then
still does not authorize public or production synchronization.
