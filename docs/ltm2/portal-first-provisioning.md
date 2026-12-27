# Move Portal-side first setup to Desktop

Desktop can already stage its own first-pairing inputs through its protected
local administrator interface. Moving the other app's inputs must preserve
the current separate approvals for the two local identities. Receiving
settings is not authorization to go public.

## Initial operator controls

For a fresh, blank Portal, enable the existing internal transport in
Supervisor, explicitly allow the first receive from Desktop, and review and
enter the Desktop public fingerprint. Portal ingress shows Portal's own
public fingerprint. That locally reviewed identity/eligibility remains an
installation control, not a way for Desktop to edit Supervisor settings.

In the protected Desktop Web UI, enter Desktop's four existing first-setup
keys and optionally the three separate Portal keys. Bind the private draft to
the Portal fingerprint and perform the separate peer review. On the next
approved startup the established pinned transport sends only the Portal-scoped
inputs. The receipt contains only the installation identity. Browser access
stays off until a separate reviewed Desktop action; public eligibility is
not created by this flow.

## Boundaries

- Keep Portal's existing ingress screen as a source of its public fingerprint
  and independent local approval. Do not expose a credential-entry screen or
  a settings write on the public Portal origin.
- Accept Portal-scoped settings only on the existing mutually pinned app
  connection, after both pins have been explicitly reviewed and verified.
  Do not obtain approval from HTTP forwarding headers, a source address,
  a shared filesystem or a certificate the caller supplied. Do not grant
  either app Supervisor privileges to write the other app's configuration.
- Use the existing fixed independent version-service origin. Desktop must
  never send its own credentials or the account provisioning key to Portal.
  Portal receives only its own three scoped keys, never an address, desired
  listener mode, raw Supervisor options or a caller-provided path.
- Preserve the existing setup sequence for any explicitly provisioned
  legacy Portal, including incomplete legacy configuration. Do not auto-retry
  an ambiguous first pairing or overwrite an existing role credential.
- Validate the new transfer before writing either pairing slot. Store only
  the Portal-owned runtime credentials after explicit local adoption. Keep
  enrollment and every browser origin off until independently approved.
  Apply the existing separately reviewed Portal origin policy after pairing.

## Verification to require

Run a fresh isolated two-app Supervisor case with only fictitious data and
explicitly reviewed identities. Confirm that effective Portal-scoped credentials
are not duplicated in its Supervisor options, are not returned to Desktop,
and the independently checked pairing works across restarts without a new
access key. Exercise ordinary paper operation while Portal is stopped.
Run the old preprovisioned first-pair and supported historical upgrade paths
unchanged. Verify that a missing review or incomplete provision leaves browser
access off. This is separate from tests of public listener eligibility and
the physical mobile acceptance run.
