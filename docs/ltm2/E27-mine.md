# E27 — Mine distrikter / My territories

The trusted local Portal composition may opt into this view with
`mountPortalLogin(root, {accountId, createReadyClient, showMine:true})`.
It reuses the already bootstrapped B62 client after authenticated passkey
completion. The only territory request is `cards.mine` with an empty body.
C17/C16 use the session's account and publisher, require active assignments
and recheck authorization before the encrypted response. No account,
publisher, loan or card selector comes from the view.

The Danish/English list renders only the territory number and whether the loan
is active and digital or on paper. Loading, no assignments, and a failed
read have distinct messages. A read may be cancelled after ten seconds or
when leaving the view; this cancellation is not available for mutating or
authentication operations. No raw server exception, protected material,
binding identifiers or revisions are shown. Rows are in memory only and
cleared at logout, unmount and page hide; a restored page reloads the
protected list. Late reads cannot repopulate a closed view. The default
synthetic app remains inert: no login/data route or auto-composition is added.
E28 map and material navigation are not part of this view.

The existing Chromium WebAuthn fixture exercises E27 over local HTTPS with
real B62 and C17/C16, fictional accounts and a virtual authenticator. It does
not verify physical-device behavior or deployment.
