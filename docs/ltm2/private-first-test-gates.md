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

## Første samlede loginprøve: hvad der skal bevises

- Kør først med fiktive data og to særskilte testmiljøer. Notér den
  eksakte Portal- og HAOS-kandidat og Desktop-version. En statusside i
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

Stop inden kontakt med almindelig HAOS, ændringer i DNS eller tillidslagre,
offentlig adgang eller virkelige data. Hvis den godkendte HTTPS-adresse
ikke er klar, fortsæt offline og hold den fysiske loginprøve åben.
