# Privat Desktop-server til LTM 2.0.0 Beta 1 på HAOS

Denne særskilte lokale HAOS-app (`ltm_desktop_fixture_beta1`) er kun til
fiktive data. Den har sin egen Supervisor-datamappe under `/data`, ingen
udgivne værtsporte, ingen værtsmapper og ingen af Home Assistants API-rettigheder.
Stable-appen og eksisterende Beta-profiler berøres ikke.

Byg en lokal app-mappe fra en **eksakt, tjekket Git-commit** med:

```sh
python scripts/stage_haos_desktop_beta.py --commit FULL_COMMIT_SHA --output ltm-desktop-fixture-beta1
```

Stageren bruger Git-træet, ikke lokale eller usporede filer. Containeren
bruger samme digest-låste Python-runtime som den fiktive Portal (amd64 og
arm64); den installerer ingen pakker eller henter data ved opstart. Dens
korte bootstrap opretter kun `/data/ltm-desktop-fictional-beta1` med
rettigheder 0700 og bruger/gruppe 10002:10002. Derefter kører Desktop som
denne bruger uden supplerende grupper. En eksisterende mappe med forkert
ejer eller tilstand afvises, ikke ændres. Brug ikke pakken i almindelig drift. En Linux-repræsentativ opstart er ikke det samme
som Supervisor-installation. Der skal særskilt aftales en isoleret
installation og bekræftes build og adgang på HAOS.

Ved den private prøve skal Home Assistant åbnes via HTTPS. Den særskilte
Desktop-session bruger en HTTPS-cookie afgrænset til Desktop-appens
Ingress-sti. Indgangen er kun Supervisorens faktiske netværksforbindelse,
ikke en browserangivelse eller et videresendt brugernavn. Det følger
[Home Assistants Ingress-vejledning](https://contributors.home-assistant.io/apps/guides/ingress/)
og [kravet til den betroede stihovedlinje](https://contributors.home-assistant.io/blog/2026/12/09/ingress-path-deprecation/).
Den lokale Desktop-administrator aktiveres og godkendes stadig af
Desktop selv. Brug en særskilt fiktiv kode.

Den afgrænsede skærm kan vise fiktive distrikter og bruge den eksisterende
Desktop-handling til at aktivere, sætte på pause og gemme Portal-adressen.
Forbindelsestjekket viser ikke bekræftet transport, før en separat Desktop-
Portal-adapter er installeret, og er aldrig i sig selv et sync-bevis.
Den fulde Desktop-grænseflades links kræver særskilt Ingress-tilpasning.
Invitation, IB-afgørelser, synkronisering, Portal-login og backup-/restore-bevis
på Supervisor er ikke dækket af denne pakke.

### What the connection button means

The default capsule has no peer credentials. It stays unavailable. The private
two-app *proof* can additionally provision separate fictional credentials with
the existing `scripts.ltm2_haos_peer_bridge prepare` command, in offline,
empty, app-owned directories. Provision the Desktop credential set only in
`/data/ltm-desktop-peer-fictional-beta1`, owned by Desktop UID/GID
`10002:10002`, directory mode 0700, credential mode 0600. The Portal
counterpart has its own files and UID, never shared keys or databases. No files
are discovered elsewhere. Keep the provisioner in a controlled rehearsal;
this is not an Add-on Store or production provisioning procedure.

A signed-in Desktop administrator's **Kontrollér forbindelsen** button uses
the existing F31 setup checks and a fresh mutually authenticated V2 A05 Hello
to the fixed app aliases. The saved browser URL is never the socket target.
Use repeated run-once Portal proof instances, not the Portal browser app, at
this stage. A valid pinned reply in quarantine is shown as
“Den fiktive Portal svarede med sin bekræftede identitet. Synkronisering er
stadig låst.” It is not sync authorization, pairing from this screen,
invitation delivery, or proof of a persisted browser result. The guarded
Desktop Hello uses a disposable Store on the app-owned supported filesystem
and never reads or mutates any existing Beta data. Missing or unsafe
credentials, failed TLS, or an unreachable peer never produce the verified
quarantine indicator.
