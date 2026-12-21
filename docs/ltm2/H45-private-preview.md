# Privat HAOS-visning med fiktivt lager

Dette er den første installationsdel, ikke den færdige testversion. Den
viser Portalens eksisterende startside og sundhedsstatus via Home Assistants
Ingress. Den har sit eget fiktive lager med 126 forkyndere og bevarer det ved
stop/start. Lagerets personer og kort udstilles ikke. Fra 0.1.1 viser installationstesten tre statiske, tydeligt fiktive kortskitser, som kan åbnes og lukkes uden læsning af kort eller ændringer i lageret. Appen
tilbyder intet Portal-login, ingen passkeys, ingen IB og ingen Desktop-sync.

Fra den kontrollerede Git-commit, kør:

```sh
python scripts/stage_haos_preview.py --private-fictional
```

Staging læser kun de angivne filer fra Git og skriver en separat lokal
appmappe. Ingen installation eller udgivelse sker med kommandoen. På en
**disponibel, privat HAOS-testmaskine** placeres resultatet som én ny mappe
i det lokale apps-område (`local_apps`, som appen til filadgang kan vise
under `/addons`). Følg [Home Assistants lokale app-forløb](https://contributors.home-assistant.io/apps/guides/testing/).
Genindlæs de lokale apps, byg og start appen manuelt, og åbn den via Home
Assistant. Brug ikke en eksisterende installation, rigtige data eller
offentlig adgang.

Der er tre særskilte verifikationer:

| Prøve | Det den kan bevise | Det den ikke erstatter |
| --- | --- | --- |
| GitHub Actions, amd64 og arm64 | Byg fra eksakt commit, loopback-sundhedsstatus og samme fiktive lager efter udskiftning og gendannelse til en ny, isoleret testvolumen | Supervisor og Ingress |
| Separat Home Assistant-udviklingsmiljø | Supervisor opdager og bygger den lokale mappe; Ingress åbner appens forside og ressourcer; registrér også genstart og watchdog | Fysisk HAOS og telefoner |
| Isoleret fysisk HAOS-test | Lokal installation, Ingress og genstart på den pågældende HAOS-enhed | Portal-login, passkeys, datagendannelse og synkronisering |

Hvis der bruges den officielle devcontainer til anden række, skal den
ligge i en særskilt disponibel udviklings-VM og kun tilgås lokalt. Brug ikke
værtsnetværk, et rigtigt HA-lager eller en eksisterende Supervisor. Notér
kildecommit og Supervisor-version, samt om forsiden, dens stil og
sundhedsstatus alle blev vist. Et almindeligt Docker-start er ikke en
bestået Supervisor-prøve. Den automatiserede watchdog-kontraktprøve
viser 503 uden cache, hvis det fiktive lager bliver utilgængeligt efter
opstart, uden at appen opretter nye data. Samme lager giver 200 igen, når
det er tilgængeligt. Prøven udløser ikke en faktisk Supervisor-genstart. CI gendanner kun fra en stoppet, fiktiv
preview-container til en anden disponibel testvolumen. Den midlertidige
krypteringsnøgle og backup gemmes ikke, og prøven omfatter hverken
Supervisors backup/restore eller den uafhængige G41-gendannelseskontrol.

Appen accepterer kun Ingress fra Supervisorens lokale socket-peer.
Loopback kan kun hente sundhedsstatus; videresendte hovedfelter tillægges
ingen autoritet. Der er ingen eksponeret værtsport, API-tilladelser eller
mapninger til brugerfiler. Under containerstart oprettes kun en privat
undermappe i denne apps egen `/data`; derefter kører serveren uden
root-rettigheder. Staging ændrer ikke H44-proben.

**Ved fysisk prøve:** Bekræft Supervisor-build, Ingress-startside, watchdog
og stop/start med samme fiktive lager. En anden maskines adgang,
produktionsdata, backup-/gendannelse og komplet integration er ikke dækket.
Hvis en separat lokal testinstallation skal nulstilles, fjernes netop den
fiktive app og dens erstatningsbare data via Supervisor. Ingen automatisk
datasletning eller genbrug af rigtige data.

### Backup, mens den fiktive app er stoppet

Manifestet vælger kold backup, så Supervisor stopper den fiktive app før
kopiering af dens SQLite-lager. En fuld backup i en separat ARM-test-VM
med Supervisor 2026.12.4 indeholdt både den lokale appkilde og databasen.
SHA-256 for databasen i backuppen matchede den stoppede apps database.
Gendan kun i et nyt, separat testmiljø, og kontrollér kilde, lager og status;
arkivkontrollen alene er ikke bevis for gendannelse.

Den fulde native prøve blev gennemført på HAOS 18.4/ARM64 i UTM og
Supervisor 2026.12.4. En separat gendannelses-VM modtog den verificerede
fulde backup. Før rettelsen gendannede Supervisor de rigtige SQLite-bytes,
men ændrede ejer og filtilstand, så appen nægtede at starte. Med
[#366](https://github.com/Bib007/LTM-Local-Territory-Manager/pull/366) kom
kandidatens egen kilde og den byteidentiske database tilbage via en fuld,
kold Supervisor-backup (`780070b5`). Første normale start genskabte
automatisk private filrettigheder og returnerede sundhedsstatus OK.
Tidligere normal stop, automatisk kold backup og vagthund blev prøvet i
den oprindelige fiktive VM. Ingen af resultaterne omfatter Portal-login,
fysisk mobil, IB eller gendannelse af rigtige data.

### Før en godkendt HTTPS-loginprøve

Previewet bag Supervisor Ingress er **stadig uden passkeys**. Browseren
ser Home Assistants origin, mens LTM-fixturen i dag binder både origin og
RP ID til henholdsvis `https://localhost:<port>` og `localhost`. Et
Ingress-link eller et certifikat alene gør dem ikke kompatible. Brug ikke
Home Assistants origin til LTM-passkeys og tilsidesæt ikke browserens
certifikatkontrol.

En mulig næste arkitektur er en separat, privat LTM-origin, som de
godkendte testenheder kan nå. Den skal have sin egen tillid og RP ID,
adskilt fra Home Assistant og fra Beta/Stable. Valg af adgangsvej, origin
og faktisk enhedstillid kommer før wiring; denne pakke tilføjer ikke en
ekstern adgangsvej.

En administrator kan kvalificere en allerede udstedt testidentitet fra
kildecheckouten, uden at ændre HAOS eller DNS:

```sh
python3 scripts/preflight_ltm2_private_https.py --private-fictional \
  --origin https://portal.example.test \
  --certificate /sti/til/fiktiv-serverkaede.pem \
  --key /sti/til/fiktiv-servernoegle.pem \
  --ca-bundle /sti/til/uafhaengig-fiktiv-tillidsrod.pem
```

Brug den forventede, uafhængigt leverede tillidsrod, ikke serverens
certifikat som tillidsrod. `portal.example.test` er kun et eksempel;
kommandoen foretager intet opslag. Prøven opretter kortvarigt en
TLS-forbindelse på loopback og kontrollerer kæde, gyldighed, nøgle og
præcist SAN. Ingen nøgle kopieres, ingen certifikater installeres, og
ingen port åbnes uden for loopback. En bestået prøve beviser kun TLS med
den angivne tillidsrod, ikke browserens tillid til den, fysisk adgang
eller passkeys. Rapporten markerer altid `haos_passkey_ready: false`.

### Separat, fiktiv prøve af LTM's passkey-origin

`scripts/start_ltm2_private_dns_fixture.py --private-fictional` går ét
skridt videre: den starter den rigtige, isolerede Portal-loginflade på
loopback med `ltm-portal-fixture.test` som fast RP ID. Det er en
testidentitet og **ikke** den kommende HAOS-adresse. Slå certifikatets
præcise SAN op mod `ltm-portal-fixture.test` og angiv de tre TLS-filer
med de samme flag som i forhåndskontrollen. CLI'en vælger selv en
loopback-port og skriver URL og fiktiv engangsinvitation til terminalen.
Eksisterende Node-afhængigheder i `portal/` skal være installeret.
Der importeres ingen data, genbruges ingen konto og sendes ingen mail.
Testdatabasen og passkey-tilknytningen fjernes ved normal afslutning.

Browserprøven bruger en midlertidig Chromium-tillidsdatabase med
den fiktive CA og en processpecifik løkkeadresse for dette ene navn.
Ingen programkode ændrer DNS, maskinens tillidslager eller reglen om
certifikatvalidering. Der er fortsat ingen forbindelse fra din fysiske
iPhone, Android eller HAOS via denne CLI. Til den samlede HAOS-brugerprøve
mangler stadig en godkendt privat adgangsvej med en dedikeret origin,
et certifikat enhederne allerede stoler på eller en særskilt aftale om
enhedstillid, og en separat prøve af Portal-login og synkronisering på den faktiske testinstallation.
Se [kriterierne for loginprøven](private-first-test-gates.md#første-samlede-loginprøve-hvad-der-skal-bevises).

### To adskilte prøver fra samme commit

`python -m scripts.stage_ltm2_private_test_pair --private-fictional`
klargør HAOS-statusappen og den separate fiktive V2-computerprøve fra
samme versionsgrundlag. `test-pair.json` har eksakt commit, Git-træ
og SHA-256 for begge arkiver. Appmappen i HAOS-arkivet installeres
kun efter den særskilte Supervisor-prøveprocedure ovenfor.
Arkiverne deler hverken lager, adgang, certifikater eller kørende
tjenester. De er ikke den færdige integrerede HAOS-brugerprøve.

### Kontrollér den modtagne HAOS-pakke før installation

Brug den fulde Git-commit og SHA-256 fra den verificerede aflevering,
ikke en checksum beregnet fra det arkiv, du lige har modtaget:

```sh
python3 -m scripts.prepare_haos_private_preview --private-fictional \
  --archive /sti/til/ltm2-haos-private-preview.tar \
  --sha256 "$FORVENTET_SHA256" --revision "$FORVENTET_COMMIT"
```

Kommandoen kontrollerer arkivet og skriver appmappen til en ny, midlertidig
mappe. Det er den mappe, der kan overføres til det separate HAOS-testmiljø.
Den installerer eller starter intet og ændrer ikke en eksisterende mappe.
HAOS-buildet i CI bruger den samme kommando. Det beviser ikke, at Supervisor
har fundet eller installeret appen på en HAOS-maskine.
