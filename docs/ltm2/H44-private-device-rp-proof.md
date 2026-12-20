# Dedicated private Portal origin from a distinct client

The #382 staged Portal app permits a fixed, auth-only RP on container
loopback. A physical phone cannot reach that socket. Home Assistant
Ingress remains control or administration only: it is still the exact
HA browser origin. The Supervisor ports setting maps a container port
to a host port, not to an interface- or client-scoped policy. Do not
substitute a blanket exposed port, host networking, an IP bookmark or an
Ingress path for a private dedicated origin.
[HA app networking](https://contributors.home-assistant.io/apps/reference/environment/#network)
and [app port configuration](https://contributors.home-assistant.io/apps/reference/configuration/).

## Recommended first private device route (not configured)

Use a dedicated neutral Beta hostname on an owned domain, with a
browser-trusted certificate covering that exact name, issued by an
approved DNS-validation process. No WAN listener is required for that
validation. Private DNS resolves it only for selected test devices on
the existing LAN or already available private access path; restrict the
network route to those devices, with no WAN port forwarding and no public
Portal service. Browser trust should come from the normal device trust
store, not a bypass, copied real private key or an extra iPhone root by
default. Publicly trusted certificates can still disclose the hostname
via transparency logs; choose a name that contains no organization or
user information. Keep the installation on the same HAOS, no Mac.

Check these before enabling the physical test:

1. Verify hostname ownership and obtain approval for the private DNS
   entry, any DNS-only issuance changes, selected devices or VLAN, and
   the local proxy/LAN policy. Confirm no public route from an external
   network and no accidental route from unapproved local clients.
2. Keep the private key in the Portal TLS owner, independent of the
   Supervisor Ingress/control identity and D19 leaf pins. Check SAN,
   complete chain, exact origin and RP ID, cert expiration/renewal,
   restart behavior, and deny when the expected certificate is absent.
   Verify the iPhone accepts the chain without any warning. If a
   manually installed root is proposed instead, Apple's full SSL/TLS
   trust step is a separate device policy decision, not automatic.
3. Approve an explicitly selectable private product RP profile and
   bind the preserved origin/HTTPS listener to the guarded Portal owner.
   Keep the fixed synthetic .test profile and both apps' data isolated.
   TLS must terminate at the reviewed Portal TLS owner: a narrow private
   pass-through edge does not rewrite HTTP Host, SNI, cookies or WebAuthn
   origin. Never accept a forwarded header as proof of the RP.
4. Register and re-use a new fictional passkey in Safari on the target
   phone; check that a changed hostname/unknown certificate is refused
   and that invites and credentials stay separate from HA or Stable.
   No real data, sync authority, or automatic re-pairing after restore.

[WebAuthn RP/origin requirements](https://www.w3.org/TR/2026/REC-webauthn-3-20260825/)
and [Apple's manually installed root trust guidance](https://support.apple.com/en-us/102390).

## Runner proof, not a deployment

The supplemental H44 check starts the same provisioned auth-only app,
unchanged and still bound only to port 9444 on 127.0.0.1. A hard-coded
test helper (not shipped in either app) relays raw TCP within a new
internal Docker bridge. It has no destination parameter, no keys and no
HTTP policy. The fixed client container has only the independently
supplied public fictional CA; it compares the end-to-end Portal
certificate and descriptor with the direct loopback reference. A same-CA
wrong SNI, untrusted CA, foreign HTTP authority and a non-selected test
container are rejected. No host port is mapped, and the actual A05
endpoint remains unavailable to the browser. The local equivalent runs
with separate loopback aliases when Docker is unavailable.

Unlike the previous WebAuthn proof, this tests a client on the other
side of a private network hop and not a browser sharing the app's
loopback. It does not exercise iPhone trust installation, automatic
DNS discovery, virtual passkeys over the hop, persistence or operational
G41. Existing D19, V2 and app manifests are unchanged.

## Offline preflight before asking for network approval

Use the separate operator-side check on a proposed ordinary-trust plan.
Install the pinned dependencies for Portal plus the optional reference
CA bundle, then run:

    python -m pip install -r portal/requirements.txt -r scripts/requirements-beta1-device-preflight.txt
    python -m scripts.preflight_ltm2_device_origin --plan private-device-plan.json --server-chain portal-public-chain.pem

Example plan shape (illustrative addresses and host only):

    {
      "profile": "ltm-beta1-private-device-plan-1",
      "origin": "https://beta.example.com",
      "rp_id": "beta.example.com",
      "owned_suffix": "example.com",
      "ha_control_origin": "https://homeassistant.local:8123",
      "reachability": {
        "dns_visibility": "private-only",
        "transport": "tls-passthrough",
        "edge_address": "192.168.20.2",
        "allowed_clients": ["192.168.20.5"],
        "wan_forwarding": false
      }
    }

The proposed first profile intentionally accepts only the exact
beta.<declared-owned-suffix> HTTPS name at default port 443, one SAN (no
wildcards or shared HA/control SAN), and one to eight individually
allowlisted RFC1918 IPv4 clients. It has no switches for arbitrary
network targets, trusted CA overrides, VPN guessing, Ingress or host
port provisioning. Its public certificate input is leaf-first PEM plus
any required intermediates, never an app private key or trust root.
It checks the chain against [certifi](https://certifi.io/)'s Mozilla
reference roots now and again with a seven-day renewal margin using
[cryptography's server-certificate verifier](https://cryptography.io/en/stable/x509/verification/).
The existing loopback/.local private-CA fixture check is unchanged and
does not satisfy this ordinary-trust profile.

The plan fields are assertions, **not** proof of domain ownership or of
how the network is configured. A passing JSON report does not verify DNS,
reachability, edge isolation, possession of the TLS key, Apple device
trust, revocation/CT, passkeys, installation or deployment. The preflight
opens no sockets, calls no resolver, does not alter trust and never says
ready to enable. Do not copy its output into an app's readiness gate.
The next approval is the actual Beta hostname and its selected private
client/edge policy; an approved device-facing persistent Portal profile
and physical Safari test remain separate.

### Separate virtual browser

The amd64 CI proof also attempts the existing registration, sign-out and
re-login journey in Chromium in a separate container on the approved peer
address. The one-shot synthetic bootstrap is transferred to that peer on
standard input, not stored as a runner artifact or included in test output.
The browser consumes only the fixed fictional HTTPS origin and a throwaway
profile with the disposable test CA. This remains a virtual authenticator,
not a phone or production enrollment.
