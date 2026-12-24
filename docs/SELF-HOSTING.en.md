# Run LTM on your own computer

Download the package for your platform from the [latest Stable release](https://github.com/Bib007/LTM-Local-Territory-Manager/releases/latest) and extract the complete ZIP. The Python packages require Python 3.9 or newer with SQLite. If the release offers a [DMG or Setup.exe](NATIVE-INSTALLERS.md) for your Mac or Windows PC, that installer includes Python.

> **LTM 2.0 (beta):** Manual installations require Python 3.10 or later with SQLite. The Home Assistant package supplies its own Python runtime.

## New installation

Open the launcher in the **Distrikt** folder of the extracted app or server package.

| Platform | Local app | Private server |
| --- | --- | --- |
| Windows | `Start-LTM-App.cmd` | `Start-LTM-Server.cmd` |
| Mac | `Start-LTM-App.command` | `Start-LTM-Server.command` |

On Linux, download the source archive from the release and run `sh Start-LTM.sh` from its `distrikt` directory. Older combined packages put the general launchers in `Distrikt-lokal`. Those launchers offer a menu for local or private-server use.

Local mode binds to this computer. Private-server mode needs your private address and a local password. It has its own data directory and must remain on your home/congregation network or your own VPN. Do not expose the application directly to the public internet.

## Update an existing installation

Download private backups first, including the separate account backup if profiles are enabled. Stop the existing app, extract the full replacement program and preserve the installation's existing data directory. Keep the previous program folder until the replacement has been checked.

Legacy `Start-Distrikt` launchers still use their existing data path. Do not switch launch methods or select a different data root during an update without understanding the difference: an empty new directory is a different installation, not proof that records were deleted.

## Stable and beta are separate

Use stable for ordinary work. The [beta guide](BETA.md) explains the separate preview channel, data directories and login. Never point a beta at production data. Opening the normal stable launcher is not the same as launching a separately configured beta.

## Data, accounts and connections

Records are kept in the selected installation's local data directory. Take your own private backups and retain a recovery plan. Territory-data ZIPs, account backups and provider connections have different scopes; see [accounts and roles](USERS.en.md) and [privacy](PRIVACY.en.md).

A normal update of the same installation preserves its records. A new computer, new data root or restore is a deliberate operation. Do not copy runtime credentials into the source repository or public website.
