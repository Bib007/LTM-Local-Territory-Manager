# G41: paired marker fixture

The default Worker is the local test fixture and has no external route.
For the HAOS beta, `beta-witness.mjs` uses the same durable SQLite marker
behind an explicitly enabled HTTPS endpoint. The checked-in configuration
is disabled and specifies no Cloudflare route. It does not deploy anything.

The two apps have separate access tokens; the operator provisions a new
pair with a third token that is never placed in an app. Set distinct SHA-256
digests as Worker secrets. Only the exact configured host and marker path
are accepted. The Worker sees two revision/digest pairs and write tickets,
not cards, names, credentials to Portal, or IB. The per-app Python adapter
can verify or advance an existing marker but cannot provision/reset one.
An approved marker is not pairing authority or permission to expose the
beta. Portal and Desktop still need their normal authenticated lifecycle.

The existing account pair remains at `/v1/marker`. A separately opted-in card
pair uses `/v1/card-marker` on the same origin, with its own fixed durable
state and separate `LTM_CARD_{DESKTOP,PORTAL,PROVISIONER}_TOKEN_SHA256` Worker
secrets. The endpoint stays disabled without `LTM_CARD_WITNESS_ENABLED=1`,
and refuses requests if either credential set is invalid or any token is
shared. Each app keeps its card token in its private
`beta-card-data-version.json`, with no fallback to the account credentials.
Both channels accept only version metadata; neither accepts card or account
records. No deployed Worker is changed by building or running these tests.
The [free SQLite-backed Durable Object limits](https://developers.cloudflare.com/durable-objects/platform/pricing/)
fit this small beta; confirm the account is on the Free plan before deployment.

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

For normal HAOS Beta, enter each role's separate card credential in its
existing pairing settings as `card_version_token`. This prepares local
credentials only. Do not initialize a live marker until the two exact
card journals have been provisioned and their genuine revision-1 pointers
have been verified on the signed pair. Never use account pointers or the
earlier CI fixture pointers as the card baseline.

An authorized operator can then initialize only the separate card marker:
`python3 -m scripts.provision_haos_card_witness --operator-provision --provisioner-file /private/card-provisioner --pointers-file /private/initial-card-pair.json`.
Both files must be owned and private. The JSON file contains exactly
`desktop` and `portal` pointers, each with `revision` and `digest` only.
The tool never replaces a marker, never retries a write, and does not
deploy the Worker or change DNS. A lost response requires reconciliation
before another action.
