# Privacy and data flows

[Dansk](PRIVACY.md)

The machine running the Python app stores the private SQLite files. A desktop browser talks to loopback; the HA version uses its configured private host, app login and LAN/VPN. No developer cloud, telemetry or AI endpoint receives app records.

| Action | What leaves the machine | Destination |
| --- | --- | --- |
| Ordinary card, publisher, IB and loan editing | Nothing to the developer | Local server only |
| View OpenStreetMap | Tile coordinates and normal web connection details, revealing the viewed area | OpenStreetMap tile service |
| Online road suggestions | Public road/postcode fragments | Address service |
| Fetch addresses/buildings | Public road/postcode or geographical bounding rectangle | Official Danish address services / OSM service |
| Optional Google connection | OAuth authorization and Google API requests | Google |
| Approved public map | An approved PDF with the digital map, printable front and address list | Chosen Google Drive account |
| Private backup export | File downloaded to your browser/device | Wherever you subsequently choose to store it |

Shared card PDFs show permitted address points with identical red dots and house numbers, plus a readable address index from page 3 onward. The index lists street, house number, optional postcode and only floor/door details approved for public sharing. Protected apartment details for do-not-call addresses are withheld; the private do-not-call list stays on the physical card back. The digital map shows the dates of the last completion and current assignment when available. After approval, the app can update them automatically. The PDF excludes do-not-call status, private notes, publisher names, previous assignments and database files.

An IB change requires a fresh browser-generated image and approval. The server can upload an approved image but does not independently generate a new OSM screenshot. Removal of obsolete public access depends on reaching Google; inspect the sharing status and resolve failures.

The browser demo uses fictional data and browser-local changes only. It has no private data import, Google publishing or connection to a real installation. The demo's static host still receives ordinary website requests; local demo state is not a shared hosted database.

Local-first design can reduce disclosure and give the operator control. It does not establish legal compliance. Follow applicable privacy law, congregation instructions and sensible access/retention practices; this document is a description of software behavior, not legal advice.

Private backups can outlive the app's 48-hour recovery window. Manage old backup copies yourself. Never post real records in GitHub issues or send them to AI for debugging.
