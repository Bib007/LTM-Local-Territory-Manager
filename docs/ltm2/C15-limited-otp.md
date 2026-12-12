# C15 · Limited synthetic bootstrap

B02 A permits a code only for an existing verified C13 invitation or a C14
Desktop-authorized reset. No ordinary OTP login or self-service issuance.
A05 remains unchanged. No public listener, mail, real account or release.

## Composition

Use the same B10 authority, connection and UTC clock for Invitations,
AccountRecovery (with invitations), LimitedOTP(recovery, secret=...) and
create_passkey_transport(..., otp=...). The factory selects the OTP verifier
exclusively. Never install a second bearer route. Supply a separate random
32-byte persistent server secret from outside SQLite and source control.
Never derive it from a password, signing key or client input. Do not generate
a new one at startup. Rotation invalidates codes and changes source MACs.
Quiesce ingress for the entire 600-second budget window before planned rotation.
Secure key provisioning and restoration remain deployment gates.

Only the trusted server may first issue the parent decision using C13/C14
and immediately discard its bearer secret, then call otp.issue(transport,
decision) on the same service. Reissue uses the same exact current decision.
Do not expose either method to a browser. C14 still revokes access at reset
authorization. The code replaces the bearer digest and can never extend the
parent authorization. A new parent invalidates outstanding codes.

C63 must handle delivery separately. Keep the opaque random 256-bit otp_id
in a protected bootstrap context and deliver only the eight-digit OTP via
the approved separate channel. Preserve leading zeros. Never put either
in a URL, log, sync, analytics, crash report or unencrypted message.
There is no delivery or account lookup endpoint in this change.

B62 encrypted auth.invitation.verify and auth.recover take exactly
{"otp_id":"<64 lowercase hex characters>","otp":"<eight ASCII digits>"}.
A keyed SHA-256 verifier covers the full normalized decision, purpose,
handle hash, issuance, expiry and code. Resending rotates both values.
Maximum lifetime is 300 seconds, capped by current evidence. Only a
confirmed pre_auth client may redeem. B12 consumes the parent and code,
reserves the nonce, rotates keys/session and checks final deadlines in one
writer transaction. Only recovery_only is granted until a new UV passkey.

## Ingress and limits

The ASGI adapter defaults to denying OTP-mode traffic. Enable direct_socket
only on an isolated direct listener with proxy headers and address rewriting
disabled at the server (including Uvicorn proxy_headers=False), no forwarded
middleware, no proxy/tunnel and no alternate listener. It trusts the original
socket peer only. Missing, ambiguous and forwarded identities fail closed.
IPv4-mapped addresses fold into IPv4. IPv6 uses /64. Broad header rejection
is deliberate for this synthetic profile. A proxy that silently rewrites
the socket address cannot be detected by the app. A future proxy requires
authenticated peer attribution and separate review before exposure.

B12 budgets still apply first. Migration 009 stores at most one code per
account and a rolling 600-second journal of at most 60 charged requests,
10 per source and five per account across both purposes. C13/C14 charge
their own existing windows too. No IP or plain request digest in C15.
Unknown handles cost source/global slots only. Invalid verified attempts
receive the same encrypted denial. No constant-time response claim.
Accounting commits before verifier work. Failure or restart cannot refund
it, and an exact replay cannot reuse a committed charge. NAT contention,
denial of service, active proxies and secure delivery remain risks.

## Mobile verification record

| Environment | Scope | Physical status |
| --- | --- | --- |
| Chromium 390×844 and 412×915 | CDP viewport, virtual UV authenticator, Python B62 client | Simulation only |
| iOS Safari | Real platform passkey and code entry | Not run |
| Android Chrome | Real platform passkey and code entry | Not run |

For a supervised physical test use only disposable synthetic fixtures on
an isolated direct LAN, approved HTTPS origin, matching exact RP ID, trusted
device certificate and pinned B62 descriptor. The device harness and secure
code handoff must be available first. Disable sync to personal accounts.
Run these steps on both platforms independently.

1. Begin and confirm B62. Enter a leading-zero code, try a wrong digit,
   resend and verify that the old pair and expired pair are rejected.
2. Redeem the new pair. Check that me, cards and files stay inaccessible.
   Cancel UV and verify no session upgrade. Complete UV with a new passkey.
3. Log out and sign in with that passkey from a new session. Authorize a
   reset, verify immediate old-session denial, then repeat enrollment and
   confirm old credentials, prior codes and replays fail.
4. Record only OS/browser versions, build SHA and pass/fail per step.
   Remove disposable credentials, certificates and fixtures. Do not record
   secrets or screenshots of codes. Physical acceptance remains pending.
