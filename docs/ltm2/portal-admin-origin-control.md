# Portal origin control in Desktop

## Current boundary

Desktop can save and check the Portal address, pause its local setup and manage
invitation mail. The ordinary card selection stays in Settings. Desktop may
adopt an existing provider key without returning it, and can write a new key
via its private loopback origin. None of those operations starts a Portal
listener, opens the public tunnel or grants access to an account.

After normal pairing, Desktop can also read and change the Portal-owned
desired browser access mode. The normal paired machine listener remains
available when browser access is off. Portal runs the existing launchers
one at a time; the public connector is never selected unless the
installation already provisioned public eligibility. The separate device-only
preview is not a fallback for either normal mode.

Supervisor options remain installation eligibility and migration inputs,
not the ordinary control. A pre-existing local deployment permits off and
private access. A pre-existing public tunnel permits off, private access and
that already configured public address; resetting or changing credentials is
not available through this control. A Portal with no provisioned paired
origin is not remotely commissioned by the control.

## First Desktop pairing

For a fresh, unpaired Desktop with no existing Supervisor peer pin or
credential fields, a current administrator can enter the four separate
version-service inputs on the protected local Desktop loopback page.
This creates a one-hour, installation-bound private draft. It does not
contact the service, pair the apps, or enable public access. The draft
can be cleared and credentials are not displayed again. The operator
reviews Portal's public fingerprint separately. Startup applies the
review only while Portal is enabled for that Desktop; a completed
pairing retires the draft rather than retaining the one-time setup key.

Existing or partially configured Supervisor credentials still take
precedence. Portal's side of first-time installation remains separately
provisioned. Desktop does not edit Portal's Supervisor settings or
commission a public tunnel.

## Trust, persistence and acceptance

1. Preserve installation pins, version service credentials, HAOS mount and
   networking configuration as installation bootstrap. Do not grant the
   Desktop or Portal broad Supervisor access to edit the other app.
2. Start the established paired machine listener independently of the serving
   origin. Isolate the paired account runtime from the local/public serving
   lifecycle. Missing origin configuration must not open another origin.
3. Define a narrow policy request on the existing authenticated machine
   channel, not the public Portal, with only `off`, `local` and `public`
   values. Recheck the live authorized Desktop admin, local Portal opt-in
   and existing pairing before commit, following the enrollment recheck
   precedent in `portal/haos_peer_transport.py`. Bind the request to the
   installation/epoch and current witnessed state. Never carry raw HA
   options, filesystem paths, container flags or credentials.
4. Persist the desired mode privately in Portal, with an ordered generation
   and a unique operation identifier so a retransmission cannot reopen an
   older mode. A pre-existing deployment with valid operator-provisioned
   mode should migrate once without altering pairing or user passkeys.
   An invalid/ambiguous record must serve no origin and must not silently
   revert to the pre-pair preview. Keep the durable desired mode separate
   from actual listener state and acknowledgements.
5. The local mode can only start the pre-approved private origin. Public mode
   can only start the pre-provisioned, eligible paired tunnel. Always stop
   the former listener and verify that it is down before opening the next;
   failed transitions remain closed. Validate intent before stopping
   a working origin. Show desired and actual status separately on Desktop.
6. Verify in an isolated Supervisor: migration preserves existing passkey
   and loan; off remains off after restart; local cannot reach the public
   connector; public without provisioned eligibility is denied; administrator
   revoked during confirmation cannot commit; malformed/old or replayed
   requests cannot change mode; ambiguous response is resolved by readback
   without issuing a new command. Verify machine pairing remains available
   while browser origin is off.

Do not remove the compatibility options used to determine existing
installation eligibility. The local Supervisor journey provisions only a
private origin and exercises local → off → local; it does not start a live
public connector. The full public connector path and physical device
acceptance remain separate from that isolated proof.
