# E26 — invitation and passkey UI

The login panel is hidden on the default synthetic loopback page. Only an
explicitly composed local test host can mount it, by providing a known
account and a fresh B62 browser client already bootstrapped against the
independently trusted descriptor and fingerprint. The panel does not discover
or provision a descriptor, account, invitation, or OTP handle. No auth API
route is added to the default app; published routes are static scripts only.

Invitation verification uses the A05/B62 payload already defined by C13, or
C15 when the host supplies the separately provisioned OTP handle. Neither
mode is a substitute for WebAuthn. After verifying an invitation, the user
must create a passkey. For return visits, they sign in with the existing
passkey. The prompt runs directly from a separate button gesture after the
challenge is ready. Timeout, cancellation, denied and uncertain states are
explained without displaying raw server responses or treating them as success.
Expired and invalid invitation codes deliberately share an explanation to
preserve the existing outward rejection contract. The code is cleared from
the form and is never placed in a URL or persisted.

The isolated test drives the UI with fictional data, local TLS and Chromium's
virtual authenticator against B62, C13 and B12. This is not a physical-device,
approved delivery, or production login check. The current trust bootstrap,
host activation and release gates are unchanged.
