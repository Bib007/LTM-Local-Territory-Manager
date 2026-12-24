# Installation and updates

[Project website](https://localterritorymanager.com) · [Fictional browser demo](https://bib007.github.io/LTM-Local-Territory-Manager/)

> **LTM 2.0 (beta):** ZIP packages and manual installations require Python 3.10 or later. This does not change the LTM 1.16 Stable requirements.

## Local computer or private server

Download the package for your platform from the [latest Stable release](https://github.com/Bib007/LTM-Local-Territory-Manager/releases/latest). App and server ZIP packages require Python 3.9 or newer. If the release offers a [DMG or Setup.exe](NATIVE-INSTALLERS.md), that installer includes Python. For a private server or Linux, see [Self-hosting](SELF-HOSTING.en.md). Stop LTM before updating and keep its existing data folder.

[Dansk](INSTALL.md)

## macOS and Windows from ZIP

Install Python 3.9 or newer from [python.org](https://www.python.org/downloads/). Extract the complete ZIP, then open `Distrikt/Start-LTM-App.command` on Mac or `Distrikt/Start-LTM-App.cmd` on Windows. If you chose a server package, open the launcher with `Start-LTM-Server` in its name.

Older combined ZIPs may use `Distrikt-lokal/Start-Distrikt.command` or `Distrikt-lokal/Start-Distrikt.cmd`. The local app normally keeps its private data in `~/Library/Application Support/Distrikt` on Mac and `%LOCALAPPDATA%\Distrikt` on Windows.

## Home Assistant OS

The app binds its own port, normally **8787**, with its own password. Access is intended for your LAN and router VPN, not public port forwarding or Nabu Casa/Ingress.

### Use your phone away from home / brug mobilen udefra

The benefit of the HA installation is that it can keep running at home while you access the same up-to-date data from your phone, iPad or computer.

1. Set up a VPN server on **your own router** (if supported), and install the corresponding VPN profile/app on the device.
2. Allow that VPN connection to reach the private LAN/VLAN containing the HA machine and TCP port 8787. A VPN that only changes internet location is not a connection to your home network.
3. Away from home, turn on that VPN and open the **same private IP address** used at home: `http://YOUR_PRIVATE_IP:8787`.
4. Sign in using LTM's own password. Use the mobile interface with the same records as at home; do not import a second database onto the phone.

På dansk: Slå router-VPN'en til på telefonen, og åbn appens lokale adresse. Du kan nu finde distrikter og arbejde i appen på farten. Appen er fortsat på dit private netværk, og Nabu Casa bruges ikke. VPN og netværksregler konfigureres på routeren; appen opretter ikke selv VPN'en.

If home Wi-Fi works but VPN does not, check the VPN's LAN routes/firewall and use the fixed private IP rather than assuming `.local` names work across the tunnel. Do not solve this by forwarding port 8787 to the public internet.

### Existing local app: safe update

1. In the running app, download a private backup from **Indstillinger → Backup og gendannelse**. Keep it outside shared cloud folders.
2. Stop **only Distrikt** in Home Assistant. Do not uninstall it.
3. Extract the new release ZIP locally on your Mac. Mount HA's `local_apps` Samba share in Finder.
4. In Terminal, type `bash ` and drag `Opdater-Home-Assistant-Mac.command` into the same line. Find it in the ZIP’s `scripts` folder, or in the main folder in version 1.12.1 and earlier. Press Enter.
5. Choose the mounted **local_apps** folder, not the app's nested folder. The helper checks source files, copies with `rsync --inplace`, verifies copied bytes and updates `config.yaml` last. This avoids Samba's `._*` temporary-file restriction. It does not delete extra files or copy databases.
6. Wait for **FÆRDIG**. On **STOP**, leave the app stopped and resolve the reported copy error before updating.
7. In HA's app store, select **⋮ → Kontroller for opdateringer**, open the existing Distrikt app, choose **Opdater**, then **Start**.
8. Keep the current options: `access_host` is your HA machine's fixed private IP, without `http://`, port or slash; `password` stays your existing app password.
9. Open `http://YOUR_PRIVATE_IP:8787` and refresh the browser. Confirm your cards and assignments remain.

Regular updates do **not** require importing a backup. Never replace or remove `/data/distrikt`.

### New local app

Copy the complete `Home-Assistant/distrikt` release folder into the mounted `local_apps` share using the helper. Refresh the HA app store, install Distrikt, set the fixed private `access_host` and a unique password of at least 12 characters, then start it. Use `http://YOUR_PRIVATE_IP:8787`.

### Repository installation

Add `https://github.com/Bib007/LTM-Local-Territory-Manager` in HA **Settings → Apps / Add-ons → Store → ⋮ → Repositories**, then choose **Distrikt → Install**. HA fetches the program itself. Set the fixed private `access_host`, the app's own password of at least 12 characters and port 8787, then start it. Future updates are installed through HA without Samba file copying. The default branch is stable; do not use `#develop` as a normal update source.

 Do not switch an existing local installation blindly: HA identifies repository-installed apps differently and may give the new instance a separate data folder. Export from the old instance, stop it, install the new one, import privately, restore the separate connection backup or reconnect your providers, and verify data before retiring the old instance. Never run competing copies as the authoritative database.

## Backups and moving between platforms

Use the application's private backup export, then import on the destination after reviewing record counts. Import replaces rather than merges. Passwords, Google credentials and login sessions do not travel in the backup. Existing public files require the documented account/republication checks.

**Home Assistant backups exclude LTM data.** Make the applicable backups inside LTM before updating, migrating or uninstalling.

- Export a data backup for territory cards, assignments, history and other records.
- Export a separate account backup if you use profiles and roles.
- Export a separate encrypted connection backup if you have saved Google Drive or address-provider credentials.

Keep the previous program ZIP for rollback. Do not downgrade after a future incompatible data migration without using the matching private backup.

## Sources

- [Home Assistant app repositories](https://developers.home-assistant.io/docs/apps/repository/)
- [Home Assistant local apps/tutorial](https://developers.home-assistant.io/docs/apps/tutorial/)
- [Google Drive and QR setup — English](GOOGLE-DRIVE.en.md)
- [Google Drive — dansk](../distrikt/GOOGLE-DRIVE-OPSAETNING.md)
- [First session with LTM](https://localterritorymanager.com/en/guide/#first-setup)

### Local do-not-call photo import (beta)

The beta's **Settings → Import → Do-not-call entries from photos** reads PNG/JPEG images on your own LTM server. Review the recognized text, choose the card, select an exact local card address and a date for every line (or explicitly skip it), then review the preview and type `IMPORTÉR IB`. Choosing an image does not write records. Previously approved images remain imported if you close the queue. Handwriting and complex layouts may require manual editing. S-12 fronts are not supported yet.

The HA package includes Tesseract with Danish and English data in its container image. On Mac/Windows, install Tesseract and its `dan`/`eng` language data on the machine running LTM; a phone using HA needs no OCR installation. See the [official installation guide](https://tesseract-ocr.github.io/tessdoc/Installation.html). Homebrew users can install `tesseract tesseract-lang`; Windows users can follow the installations linked by that guide and enable PATH or the standard Program Files/Tesseract-OCR location. LTM does not automatically install software on desktop. The import shows when the engine or Danish data is missing.

Images and text are not sent to an external AI or OCR service. Temporary files are removed after local recognition; unapproved OCR results are RAM-only and expire after five minutes. Only explicit approval adds do-not-call entries to the local database. Only addresses already on the chosen card can be imported. HEIC/PDF must first be converted to PNG/JPEG. Limits: 20 images, 12 MB per original and 60 MB total.
