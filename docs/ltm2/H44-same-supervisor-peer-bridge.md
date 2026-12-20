# Two private app endpoints, one Supervisor (fictional Beta 1)

Use separate local app IDs and separate storage for Portal and Desktop/server.
For an install from local app folders, Supervisor registers the displayable
app ID as DNS with underscores replaced by dashes. The proposed private
peer endpoint is `local-ltm-portal-fixture-beta1:9243`; Desktop/server
(`local-ltm-desktop-fixture-beta1`) initiates. An install from a URL has a
different repository prefix and needs a review of its endpoint/certificate;
this capsule refuses arbitrary hostnames or URLs. The address and port are
not credentials. Pin distinct peer certificates and a disposable trust
root, enforce Portal's matching SAN, and keep the app transport separate
from Ingress. Do not publish port 9243, use host networking, grant either
app a Supervisor role, or use forwarded headers for LTM identity.
[Supervisor app networking](https://contributors.home-assistant.io/apps/guides/communication/)
and [runtime environment](https://contributors.home-assistant.io/apps/reference/environment/).

The H44 bridge rehearsal uses the exact staged image for both temporary
containers on a private IPv4 Docker network, matching Supervisor DNS and
subnet conventions with no port mappings. Offline fixture provisioning
creates separately mounted peer capsules (each sees only its key; Portal's
capsule alone has its disposable pairing database). Desktop derives the
request from its verified D20 outbox. Both sides match the same A05
envelope and RFC 9266 binding from that socket. The Hello is
`QUARANTINED`; the real guarded D20 batch posted to exchange gets 404,
without a Portal domain write. This is native Docker CI, not a Supervisor
installation, browser, or configured app runtime on the user's HAOS.
The local loopback-alias test covers both actual socket entry points but
does not claim to verify the Docker network or Supervisor DNS.

## Browser origin is separate

Supervisor Ingress is an authenticated HA UI path forwarded from
`172.30.32.2`, normally to the app's internal 8099. It can expose existing
status/administration; it is not the 9243 peer transport or a separate
browser origin. The outer HA page's exact origin is what a browser
sees (HTTPS only if already configured and trusted by the phone). A
different path or `X-Ingress-Path` does not give Portal a distinct relying
party ID. Do not treat internal Docker DNS, an HTTP private IP, or the
HA login as a trusted Portal passkey origin. The first Portal login still
requires a separately approved device-reachable trusted Portal HTTPS
origin and exact RP binding; no DNS/TLS/proxy changes are performed by
this capsule. [Supervisor Ingress](https://developers.home-assistant.io/docs/apps/presentation/#ingress)
and [WebAuthn RP and origin requirements](https://www.w3.org/TR/webauthn-3/#relying-party-identifier).

## Same-host restore

Neither app's own `/data` or `app_config` can hold an independent witness:
a restore of that app restores those directories along with it. For
the private fictional trial, the simplest possible location to review is
a dedicated host-scoped witness directory outside both app backups
(e.g. a dedicated test-only directory under HAOS `/share`, owned by one
witness process). Never share a writable ledger between the two apps,
grant broad write access to Home Assistant's folders, or assume a scoped
mount exists just because HAOS can map all of `/share`. Before using such
a location, verify narrow access, owner, what can restore it, and behavior
under restart and app-only restore. A full backup can include `/share`;
a full host rollback that includes it needs explicit quarantine and a
fresh fictional pair/epoch, not automatic reactivation. No third HAOS and
no Mac dependency. Until placement and writer-fenced joint verification
are approved and verified, the bridge must not accept writes or ACKs.
[HAOS backup contents](https://www.home-assistant.io/common-tasks/general/backups/#what-a-backup-contains-and-where-its-stored)
and [Supervisor backup parts](https://contributors.home-assistant.io/os/supervisor/architecture/).
