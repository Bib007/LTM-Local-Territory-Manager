# C13 · Synthetic invitation bootstrap

A04/A05 ownership and B11/B62/B12 transport remain unchanged. No public
route, Desktop sync event, sender, OTP or recovery implementation is added.

Desktop must authenticate the administrator and exact immutable Decision
(including the current per-account increasing sequence, UTC seconds, purpose
and all IDs). Supply a trusted local verify_admin(decision) that checks this
decision is still authorized at both issuance and redemption. No adapter
means denial. Never trust a browser role or pass an unverified flag. Use the
B10 authority with verified freshness and the same trusted UTC clock throughout.
Serialize issue() on the owned service connection outside other transactions.
Only hand off the returned 256-bit bearer secret after commit. Never put it in
a URL, logs, sync, telemetry or plaintext mail. Delivery awaits C63 review.

Construct Invitations(db, authority, verify_admin=..., clock=...) and pass its
bound verify_grant as verify_grant to create_passkey_transport on that same
connection. Only B12 may call it after B62 confirmation and B12 _context.
Send exactly {"invitation_token":"<64 lowercase hex characters>"} inside
auth.invitation.verify. The account comes exclusively from the stored decision.
The first successful presenter binds the secret to the confirmed client, session,
keys and signed request. There is no client key at issuance. Theft before first
use remains a risk. No production use pending delivery and independent review.

Migration 006 retains one decision per account, SHA-256 digest until use and
a binding digest afterwards. Newer decisions invalidate pending tokens. A
redeemed grant blocks overlapping issuance until expiry. Max lifetime 600 s
(synthetic, shorter than provisional A04). Any B12 credential including a
revoked tombstone precludes invitation. B12 committed global minute/hour and
session-token budgets cover failed guesses even across ordinary restarts.
B11 additionally limits bootstrap attempts in memory. These are not C15 OTP
counters. Restores require A04 epoch rotation and renewed trust evidence.

Consumption, nonce, session/key rotation and B12 deadline checks share one
writer transaction. Failure rolls back redemption, never ingress charges.
Only recovery_only is granted. Registration still requires a new UV passkey.
