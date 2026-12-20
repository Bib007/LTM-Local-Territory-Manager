# Acceptance: update the existing HAOS Desktop Beta from a PC

This is an offline model over normalized observations from a disposable
fictional HAOS rehearsal, not a published update or a request to modify the
owner's installation. No Mac, new Desktop app, real data or network endpoint
belongs in the evidence. Run the synthetic tests or pass a small manually
normalized fictional JSON file to
`python3 scripts/check_haos_beta1_delivery.py --private-fictional FILE`.
The corresponding test fixture lists the expected input shape. The checker
does not authenticate observations, connect to Supervisor, or authorize a
release even when all gates pass.

1. **Keep the same Store identity.** [Supervisor 2026.12.0](https://github.com/home-assistant/supervisor/blob/2026.12.0/supervisor/store/utils.py#L233-L238)
   lowercases the repository source URL, hashes its UTF-8 bytes with SHA-1
   and uses the first 8 hex characters as repository ID. The exact existing
   configured [Beta source](https://github.com/Bib007/LTM-Local-Territory-Manager/blob/188bc0d6fe06d0f57c3c76773da1f2433ae828c5/repository.yaml)
   is `https://github.com/Bib007/LTM-Local-Territory-Manager#beta`, repository
   `9e5a50d1`, manifest slug `distrikt_beta`, full Supervisor ID
   `9e5a50d1_distrikt_beta`. Confirm the **configured source** in the
   Store repository record, not its public description URL. Compare
   app info for the installed item with the Store-offered item. Both
   must have that exact full ID and repository, advertise installed
   1.16.0-beta.10 and offer 2.0.0-beta.1 as an **Update**, not Install.
   `local_distrikt_beta`, `ltm_desktop_fixture_beta1`, a different Git
   URL/branch, and a detached/no-update app fail this gate. A local
   source discovery or local-slug update cannot reproduce this remote
   Store identity.
2. **Prove the PC browser still opens Desktop.** The
   [published Beta 10 manifest](https://github.com/Bib007/LTM-Local-Territory-Manager/blob/188bc0d6fe06d0f57c3c76773da1f2433ae828c5/distrikt/config.yaml)
   maps port 8788 and points its Web UI to the private HAOS LAN/VPN address.
   From a PC browser, first record a working Beta 10 fictional login.
   Then verify the same app on the same disposable HAOS displays Desktop
   Beta 1, retains authenticated access and opens the actual workspace.
   Retain the private port mapping or obtain explicit approval, document
   and verify a replacement private browser route. Port availability,
   forwarded loopback, an API ping or an attached Portal client is not a
   PC Desktop proof. The #382 one-shot offline fixture leaves host port
   8788 disabled on purpose and **cannot pass this gate** as staged.
3. **Record three separate backup concepts.** The old Supervisor manifest
   says `backup_exclude: ["*"]`; a Supervisor backup alone does not back up
   the existing app volume. Retain the independent LTM record ZIP; test
   its schema and checksum and restore it in a fresh old app before an
   upgrade. This is a records export, not credentials, app storage or an
   old Docker image. Separately stop the old app and retain a consistent
   cold copy of `/data/distrikt-beta` (including sidecars and options) on
   another owned volume. Before a delivery claim, check the copy and
   rehearse rollback on a fresh copy using the exact retained **old**
   image; a new image and old records, or old code with a new modified
   profile, is not that rollback. See the [disposable rehearsal](private-haos-beta10-upgrade-rehearsal.md).

Hold the existing 1.16 Stable app entirely outside these observations.
No label, release, actual update, real checkout, or exposure is performed
by this checklist or its offline model.
