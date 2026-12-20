# Første private LTM 2.0.0-prøve: hvad der mangler

Dette er ikke en installationsgodkendelse. Brug kun et nyt testmiljø og
fiktive data. Ændr ikke en eksisterende HAOS-installation, dens DNS,
certifikater eller backups.

| Del | Kan prøves nu | Resterende kontrol |
| --- | --- | --- |
| Computer | Lokal HTTPS, Desktop-invitation, passkey, S-12 og tre kortændringer til Desktop. | En rigtig operatørs oplevelse og forhold uden for Chromium. |
| HAOS-status | Verificeret på en isoleret ARM64 HAOS-VM: Supervisor fandt og byggede appen, Ingress viste status, og genstart, vagthund og gendannelse bevarede det fiktive lager. | Gentag for den næste kandidat. Statusappen har ikke Portal-login, IB eller synkronisering. |
| HAOS Portal-login | Ikke en del af statusappen. | Beslut særskilt intern HTTPS-adresse og tillid på testenheder; test derefter Portal-login og synkronisering på det samlede miljø. |
| iPhone og Android | Ejeren bekræftede 11. december, at den separate A61-prototype virkede fysisk på Mac og iPhone over lokalt HTTPS, inklusive passkey. | Gentag ikke A61-prøven som en forudsætning. Prøv den samlede HAOS/Portal-kandidat på de relevante enheder, og brug [mobil-tjeklisten](E67-mobile-check.md). Android og den samlede kandidat er ikke dækket af A61-resultatet. |

## Hold Supervisor-status og telefonadgang adskilt

Den mindst indgribende vej til første **statusprøve** er en ny disponibel
HAOS-VM uden eksisterende HA-data. [Home Assistant OS understøtter VM-installation](https://www.home-assistant.io/installation/alternative/).
En [officiel Supervisor-devcontainer](https://contributors.home-assistant.io/os/supervisor/development/)
kan bruges i et særskilt udviklingsmiljø til at kontrollere lokal app, build
og Ingress, men den dokumenteres ikke som fysisk HAOS. Brug ikke
udviklingscontaineren mod en eksisterende installation. Til en statusprøve
er ingen ekstern Portal-adresse, Cloudflare-ændring eller telefon nødvendig.

Ved den første godkendte **loginprøve** skal den separate Portal-adresse
kun kunne nås fra de valgte testenheder. Den skal have sit eget HTTPS-
certifikat og passkey-domæne. [Home Assistant Ingress](https://contributors.home-assistant.io/apps/guides/ingress/)
er en proxy under Home Assistants login og kan ikke genbruges som LTM's
separate testdomæne. Et lokalt testnet er førstevalg. En
[privat Cloudflare-rute](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/private-net/cloudflared/connect-private-hostname/)
er kun en senere mulighed, hvis fjernadgang faktisk er nødvendig. Hverken
klienttilmelding, ruter, offentlig adgang eller certifikattillid ændres
som del af statusprøven.

Ved en ny Supervisor-prøve, notér: kildecommit, arkivets SHA-256,
virtualisering/fysisk hardware, Supervisor-version, ingen eksisterende
data, build, forside, sundhedsstatus, to genstarter og om samme fiktive
installation blev bevaret. Slet kun det disponible testmiljø bagefter.

## Særskilt 2.0-lagerprøve på HAOS

Klargør det lokale testapp-byg fra den kontrollerede commit:

```sh
python3 scripts/stage_haos_preview.py --private-fictional --v2-storage-rehearsal
```

Varianten har sit eget app-ID og private lagerområde. Den opretter et nyt
fiktivt 2.0-lager med en fast 126-personers prøve, genåbner det skrivebeskyttet
og afviser et ældre 1.x-lager, et brugt eller parret lager og ukendte filer.
Den almindelige HAOS-statusapp og dens data er uændrede. Prøven udstiller
kun status og Portalens eksisterende startside via Supervisor; ingen login,
IB, synkronisering eller værtsporte bliver aktiveret. Den planlagte private
beta kan være en særskilt app på samme Supervisor som almindelig HAOS,
fordi app-ID, container og data er adskilt og ingen værtsport bruges i denne
prøve. Klargør og verificér først pakken uden den fysiske installation; den
fysiske installation ændres kun efter godkendelse. Flyt aldrig en lagerfil
fra en anden LTM- eller HAOS-app ind i prøven.

Kontrollér build, forside og sundhedsstatus samt samme lager efter kold
genstart i et isoleret testmiljø. Dette beviser 2.0-lagerets start og genåbning,
ikke en parring, login eller en samlet beta. Det parrede V2-spor kræver
fortsat egen HTTPS-origin, live Desktop-bevis og en særskilt lifecycle for
parring og genstart; de eksisterende loopback-begrænsninger ændres ikke.

## Beta 1: sammenhængende lokal HTTPS-prøve

Første private HAOS-kandidat bruger kun fiktive data. H45-status via Ingress
kan bevares, men det er ikke Portal-login: Ingress bruger Home Assistants
origin. Beta 1 skal have sin egen lokale HTTPS-adresse, som Mac og iPhone kan
nå på det isolerede testnet, og et RP ID der er nøjagtigt samme værtsnavn.
Cloudflare kan vente, så længe den lokale browseradgang er sikker. Selve
adressens opsætning og ændring af enhedstillid kræver særskilt aftale.

Afprøv certifikat og nøgle for det foreslåede testnavn, før nogen enhed ændres:

```sh
python3 scripts/preflight_ltm2_private_https.py --private-fictional \
  --origin https://ltm-beta1-test.local:8443 --beta1-lan-rp ltm-beta1-test.local \
  --certificate beta-server.pem --key beta-server.key --ca-bundle beta-test-ca.pem
```

Dette kontrollerer kun kæde, nøgle, eksakt SAN og det forventede RP ID via et
midlertidigt loopback-forsøg. Værtsnavnet er et eksempel. Det opretter ikke
DNS, lytter ikke på lokalnettet og tilføjer ikke tillid på Mac eller iPhone.
Forvent fortsat `lan_binding_verified: false` og `mobile_passkey_verified: false`.
En test-CA må ikke genbruges til andre formål; godkend først tillid til netop
den aftalte test-CA og fjern den efter prøven. [Apple forklarer manuel
certifikattillid](https://support.apple.com/en-us/102390).
Når der findes én HAOS-kandidat, prøves dens faktiske origin og RP ID uden
certifikatadvarsel på Mac og iPhone, derefter invitation, adgangsnøgle og
aflevering med Desktop-bekræftelse. Den tidligere A61-prøve skal ikke køres om.

## Kør den aktive Portal fra et HAOS-formet CI-image

H44 bygger et separat privat prøveimage fra V2-arkivet og det tilhørende
browserbundt på amd64 og arm64. Det kører som UID 10001, uden netværk uden
for containerens loopback, uden værtsport og uden Supervisor-API eller
Ingress. Prøven starter den rigtige V2-Portal med særskilt verificeret HTTPS,
binder en fiktiv Desktop-forbindelse via eksisterende mTLS og læser den
rigtige loginside og dens ressourcer. Den sammenholder descriptor med
launcherens pin, afviser forkert adresse og udskriver hverken pin eller
invitation. En probe uden kortændringer kan ikke rapportere godkendt synk.

Dette image er fortsat ingen installerbar HAOS-app. Den aktive prøve bruger
kun det eksisterende midlertidige 2.0-lager og har ingen forbindelse til
den særskilte lagerprøve eller rigtige data i /data. En browser iPhone-prøve
er ikke kørt i imaget. De særskilte Chromium-prøver dækker adgangsnøglen og
kortændringerne.

**Næste tekniske forbindelse:** Lad en særskilt, app-ejet HAOS-runtimeejer
forvalte en fast, privat /data-slot. Runtimeejeren skal kunne åbne en
eksisterende, eksakt parret v2-identitet med sammenhørende database og
D21-guard, verificere ejerskab/inode og afvise uafklarede pending-markører.
Den må ikke automatisk adoptere et tidligere slot eller kopiere en
midlertidig fixture til drift. En frisk, eksakt mTLS-bundet Desktop-attest
skal kunne verificeres efter genstart, uden at Portal åbner Desktop-databasen
eller forlænger en gammel attest. Først derefter kan Portal aktiveres på den
godkendte særskilte HTTPS-adresse. Bevar den eksisterende SyntheticInbox-
og loopback-afgrænsning for udviklerprøven.

## A05 V2-forbindelsen på tværs af en procesgrænse

Den private kildepakke indeholder en D19-prøve, der starter en særskilt
Desktop-proces med sin egen fiktive peerregistrering og D20-journal.
Desktop danner A05 V2-hello fra sin egen verificerede journal og sender
den over mTLS til Portal på loopback. Portal læser ikke Desktops database,
og Desktop får ikke adgang til Portals database. Begge ender afviser
forkert rådighedsbevis: Desktop afviser et forkert Portal-fingeraftryk, og
Portal afviser både en klient uden certifikat og en særskilt klientnøgle
signeret af samme test-CA. En forkert epoke, payload-hash
eller anden rute accepteres heller ikke.

Den autentificerede hello får det lukkede A05-svar *QUARANTINED* uden
domæneændring, kvittering eller ny autorisation. At Desktop har tre lokalt
committede hændelser, betyder ikke, at Portal har modtaget dem. Der er
ingen ny browseradgang, ændring af standard-D19 eller åbning på netværket.

Næste nødvendige led ligger mellem D20 og D21. I den nuværende fiktive
samme-maskine-prøve læser CommittedSource.capture Desktops committede
journal lokalt via capture_synthetic_snapshot. Den giver guard-revision,
prefix, aktuelt scope og oprindelig kort frist til de bevogtede D21-
transaktioner. prepare_synthetic_exchange og committed_receipt binder
også det konkrete batch og svaret til samme forsøg. På delt hardware kræves
en verificerbar afsenderattest for den eksakte tilstand og det eksakte
forsøg, med uafhængig G41-forankring af, at hverken Desktop eller Portal er
gendannet til en ældre generation. Portal skal afvise et udløbet,
erstattet eller frakoblet bevis under samme bevogtede commit. En rapporteret
journalstatus i hello, et korrekt certifikat eller en ny forbindelse giver
ikke denne autorisation.

A05 V2 har felter til rapporteret journaltilstand og stream-position, men
ingen godkendt, uafhængig restore-attest. En ny G41-kontrakt kræver en
beslutning om, hvor en monoton generation og journalforankring kan holdes
uden for begge installationers gendannelsesområde, og hvem der må
forny den. Den kræver et versionsstyret bevisformat og en atomisk
verifikations- og fencingregel. Den private prøve fortsætter derfor med
det eksisterende transportformat og afviser synkronisering.

H44 kører samme probe fra det aktive, staged containerimage på både
amd64 og arm64 med netværk slået fra og kun skrivbar, midlertidig /tmp.
Det beviser pakkeindhold og peer-transport i containeren, ikke overførsel
af distriktshændelser, HAOS-installation eller adgang fra en anden enhed.

### Fiktiv G41-prøve: en separat Portal-markør

Den isolerede integrationstest fører en særskilt, synkroniseret markør
uden for den mappe, der gendannes i prøven. Den angiver kun installation,
epoke, stream, commit-id, revision, vandmærke og eksisterende hashes. Den
bruger D21's eksakte committede mærke og kræver samme låseerhvervelse
før og efter den lokale app-commit. Med den særskilte mappe uændret afvises
en gendannet ældre database **og** dens lokale guard. Afbrydelse før
app-skrivning eller mellem app-commit og den særskilte commit ender i
karantæne. Genstart må ikke færdiggøre en tidligere pending markør.

Prøven er ikke tilkoblet en Portal-rute eller app-start. Den beviser ikke
strømsvigt, gendannelse af begge mapper samtidigt, Desktop-forankring,
fencing på tværs af hosts eller en egnet placering på HAOS. Den genbruger
det eksisterende lokale D21-bevis og tilfører ingen nye wire-formater.

### Fiktiv G41-prøve: en separat Desktop-markør

Den tilsvarende Desktop-prøve kræver en aktuel lokal administrator og
den samme skrivebillet fra den bevogtede D20/D24-transaktion. Når kun den
lokale Desktop-database, skrivejournal og kontrolfil erstattes af en ældre,
internt gyldig kopi, afviser den uændrede, særskilte markør kopien.
En afbrudt transaktion må hverken genoptages med den tidligere kopi eller
den nyere kopi, og en anden skrivebillet må ikke afslutte den. Prøven
åbner ingen tjeneste; den er ikke et bevis for samtidig gendannelse af
begge maskiner og markørerne eller for automatiske afgørelser over net.

### Fiktiv G41-prøve: to lokale observatører, én separat markør

Tests på to lukkede, parrede testdatabaser genåbner D20 og D21 i hver
sin proces. De sender kun installation, modpart, epoke, stream,
commit-id, vandmærke og eksisterende journalhash gennem nedarvede
test-pipes. Ét separat kontrolpunkt afviser ældre, lokalt gyldige
snapshots af enten eller begge apps, så længe kontrolpunktet består.
Der er ingen A05-udvidelse eller samtidig skrivelås på tværs af apps.
Det er en offline kontrol, ikke en tilladelse til at sende hændelser.

Ejeren har valgt den eksisterende Mac til den lille kontrolkvittering,
uden for LTM- og HAOS-appbackupperne. Ved fuld Mac-gendannelse anvendes
en frisk fiktiv parring, ikke genoptagelse af de gamle testdata.
Placeringen kræver ikke en ekstra maskine eller tjeneste.

Den valgte placering kræver et godkendt format, eksakt D19-binding
og kontrol i begge eksisterende writes og ved offentliggørelse af
kvitteringen, før den kan åbne en Mac↔HAOS-overførsel.

## Første samlede loginprøve: hvad der skal bevises

- Brug fiktive data i en særskilt app på den eksisterende HAOS, når
  installation er godkendt, og genbrug den kompatible Beta Desktop.
  Notér de eksakte versioner af Portal, HAOS og Desktop. En statusside i
  Ingress må ikke åbne en genvej til Portal-login.
- Brug kun en særskilt HTTPS-adresse, som er godkendt til testen. Fra hver
  testenhed skal den åbne i en almindelig browser uden certifikatadvarsel,
  ekstern konto eller klientapp. Notér den faktiske origin og RP ID,
  men gem ikke invitationskoder, nøgler, cookies eller persondata i testloggen.
- Registrér en fiktiv passkey fra Desktop-invitationen, log ud og log ind
  igen fra samme browser. Test en forkert test-origin og udløbet invitation
  i en isoleret browserprøve; der må ikke komme en session eller data.
- Afslut én fiktiv rejse: Mine distrikter, åbn kort, meld gennemgået,
  aflever, og kontrollér Desktop-kvittering. Kontrollér særskilt, hvad
  Portal viser før og efter Desktop har kvitteret. Se også
  [mobil-tjeklisten](E67-mobile-check.md).
- Registrér lokal Chromium og WebKit separat fra iPhone/Safari og
  Android/Chrome. En browseremulering, en TLS-forhåndskontrol eller en
  separat Cloudflare-klientprøve tæller ikke som fysisk browserprøve.

Installér ikke på den fysiske HAOS, og ændr ikke DNS eller enhedstillid
uden godkendelse. Brug ikke offentlig adgang eller virkelige data. Hvis
den lokale HTTPS-adresse ikke er klar, fortsæt med den isolerede
udviklingsprøve og hold den fysiske loginprøve åben.
