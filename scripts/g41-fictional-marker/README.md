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

The separate CI integration fixture connects the existing D20 and D21 commit
guards to workerd through a private subprocess. It runs the actual fictional
Desktop write and mTLS Portal delivery, closes and restores the SQLite
databases and local guards individually and together, and checks that only
the newest matching pair is accepted. A second test follows a fictional card
through claim, review, return and a verified receipt in the Desktop journal.
The hooks exist in the fixture, not in
either installed application.

Next: use the actual browser and both packaged processes with the guard still
in place. The tests here call Portal actions directly, not through its UI.
An isolated end-to-end pass still does not authorize public or production sync.

The separate package readback starts two Python processes using only their
respective staged app source. It reads disposable copies after the fixture's
commit and checks their full guards against the independent marker. This does
not start the two installed services or prove cross-app commit authority.

The separate Desktop writer test runs one seeded reservation from the staged
Desktop package. Its subprocess waits on the independent marker before
starting SQLite and before reporting success. The Portal fixture then imports
the committed Desktop prefix over its existing mTLS exchange. This uses
disposable data and does not start a second installed app service.

The two-package journey also runs the Portal writer in a subprocess that
imports the staged Portal's code rather than the worktree. It takes the
reservation produced by the staged Desktop writer, returns the territory,
and verifies the Desktop journal. In CI Chromium connects to the staged
Portal frontend over a real loopback HTTPS connection and trusts only a
disposable test certificate authority. There is no request interception for
this path. It still runs the bounded fictional service, not the normal
application endpoints or a Home Assistant Supervisor installation.
